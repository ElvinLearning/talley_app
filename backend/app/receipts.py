from contextlib import closing
from datetime import date
from io import BytesIO
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError
from pydantic import Field, ValidationError
from starlette.datastructures import UploadFile

from .auth import current_user
from .db import connect
from .estimating import StrictModel
from .workflow import now, worker_board

router = APIRouter(prefix="/api/work/{board_id}/receipts")
MAX_UPLOAD = 6 * 1024 * 1024


class ReceiptFields(StrictModel):
    request_key: UUID
    vendor: str = Field(min_length=1, max_length=120)
    amount_cents: int = Field(gt=0, le=100000000)
    purchased_on: date


class SampleRequest(StrictModel):
    request_key: UUID


def normalize_photo(data):
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 24_000_000:
                raise HTTPException(422, "Choose a smaller receipt photo.")
            image.thumbnail((2000, 2600))
            clean = ImageOps.exif_transpose(image).convert("RGB")
            clean.info.clear()
            output = BytesIO()
            clean.save(output, "JPEG", quality=86)
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError, UnidentifiedImageError):
        raise HTTPException(422, "Choose a readable JPEG, PNG or WebP receipt photo.")


def save_receipt(board_id, user, fields, photo, sample=False):
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        worker_board(conn, board_id, user)
        key = (board_id, user["id"], str(fields.request_key))
        existing = conn.execute("SELECT id FROM job_receipts WHERE board_id=? AND submitted_by=? AND request_key=?", key).fetchone()
        if existing:
            return {"id": existing["id"]}
        if sample:
            # One reusable example per user/job keeps repeated public demos from inflating spend.
            existing = conn.execute("SELECT id FROM job_receipts WHERE board_id=? AND submitted_by=? AND sample=1",
                                    key[:2]).fetchone()
            if existing:
                return {"id": existing["id"]}
        row = conn.execute("""INSERT INTO job_receipts(board_id,submitted_by,request_key,vendor,amount_cents,
                              purchased_on,created_at,photo,sample) VALUES(?,?,?,?,?,?,?,?,?)""",
                           (*key, fields.vendor, fields.amount_cents, fields.purchased_on.isoformat(), now(), photo, sample))
        return {"id": row.lastrowid}


@router.post("", status_code=201)
async def upload(board_id: int, request: Request, user=Depends(current_user)):
    if user.get("demo_access"):
        raise HTTPException(403, "Sign in to upload a receipt photo, or use the sample receipt.")
    with closing(connect()) as conn:
        worker_board(conn, board_id, user)
    # The app sends a multipart file with a known length. Bound the entire request before decoding.
    length = request.headers.get("content-length", "")
    if not length.isdigit() or int(length) > MAX_UPLOAD + 16384:
        raise HTTPException(413, "Choose a photo under 6 MB.")
    async with request.form(max_files=1, max_fields=4) as form:
        photo = form.get("photo")
        if not isinstance(photo, UploadFile):
            raise HTTPException(422, "Attach a receipt photo.")
        try:
            fields = ReceiptFields.model_validate({k: v for k, v in form.items() if k != "photo"})
        except ValidationError:
            raise HTTPException(422, "Enter a store, valid purchase date and positive receipt total.")
        data = await photo.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "Choose a photo under 6 MB.")
    return save_receipt(board_id, user, fields, normalize_photo(data))


@router.post("/sample", status_code=201)
def sample_receipt(board_id: int, payload: SampleRequest, user=Depends(current_user)):
    if not user.get("demo_access"):
        raise HTTPException(403, "Sample receipts are available in the public demo.")
    fields = ReceiptFields(request_key=payload.request_key, vendor="Sample Supply", amount_cents=4872,
                           purchased_on=date.today())
    image = Image.new("RGB", (480, 340), "white")
    draw = ImageDraw.Draw(image)
    draw.multiline_text((32, 28), "SAMPLE SUPPLY\n\nDemonstration receipt\n\nMaterials       $48.72\n\nTOTAL           $48.72",
                        fill="black", font_size=22, spacing=5)
    output = BytesIO()
    image.save(output, "JPEG")
    return save_receipt(board_id, user, fields, output.getvalue(), sample=True)


def visibility(user):
    if user.get("demo_access"):
        return " AND r.sample=1", ()
    if user["role"] == "worker":
        return " AND r.submitted_by=?", (user["id"],)
    return "", ()


@router.get("")
def ledger(board_id: int, user=Depends(current_user)):
    extra, args = visibility(user)
    with closing(connect()) as conn:
        worker_board(conn, board_id, user)
        conn.execute("BEGIN")
        totals = conn.execute("SELECT COUNT(*) AS count, COALESCE(SUM(amount_cents),0) AS total_cents "
                              "FROM job_receipts r WHERE board_id=?" + extra, (board_id, *args)).fetchone()
        rows = conn.execute("""SELECT r.id, r.vendor, r.amount_cents, r.purchased_on, r.created_at, r.sample,
                               u.name AS submitted_by FROM job_receipts r JOIN users u ON u.id=r.submitted_by
                               WHERE r.board_id=?""" + extra + " ORDER BY r.id DESC LIMIT 100", (board_id, *args))
        return {**dict(totals), "items": [dict(r) for r in rows], "sample_only": bool(user.get("demo_access"))}


@router.get("/{receipt_id}/photo")
def photo(board_id: int, receipt_id: int, user=Depends(current_user)):
    extra, args = visibility(user)
    with closing(connect()) as conn:
        worker_board(conn, board_id, user)
        row = conn.execute("SELECT photo FROM job_receipts r WHERE r.board_id=? AND r.id=?" + extra,
                           (board_id, receipt_id, *args)).fetchone()
        if not row:
            raise HTTPException(404, "Receipt not found")
    return Response(content=row["photo"], media_type="image/jpeg")
