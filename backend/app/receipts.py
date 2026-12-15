from contextlib import closing
from datetime import date
from io import BytesIO
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError
from pydantic import Field, ValidationError
from starlette.datastructures import UploadFile

from . import receipt_ocr
from .auth import admin, current_user
from .db import connect
from .estimating import StrictModel
from .workflow import now, worker_board

router = APIRouter(prefix="/api/work/{board_id}/receipts")
MAX_UPLOAD = 6 * 1024 * 1024
DEMO_DAILY_LIMIT = 25
EFFECTIVE = """COALESCE((SELECT adjusted_cents FROM receipt_adjustments a
                          WHERE a.receipt_id=r.id ORDER BY a.id DESC LIMIT 1), r.amount_cents)"""


class Adjustment(StrictModel):
    request_key: UUID
    expected_cents: int = Field(ge=0, le=100000000)
    amount_cents: int = Field(ge=0, le=100000000)
    reason: str = Field(min_length=1, max_length=500)


class ReceiptFields(StrictModel):
    request_key: UUID
    vendor: str = Field(min_length=1, max_length=120)
    amount_cents: int = Field(gt=0, le=100000000)
    purchased_on: date


class SampleRequest(StrictModel):
    request_key: UUID


def normalize_photo(data, label="receipt photo"):
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 24_000_000:
                raise HTTPException(422, "That photo is too big. Try taking it again.")
            image.thumbnail((2000, 2600))
            clean = ImageOps.exif_transpose(image).convert("RGB")
            clean.info.clear()
            output = BytesIO()
            clean.save(output, "JPEG", quality=86)
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError, UnidentifiedImageError):
        raise HTTPException(422, "That photo didn't come through. Try taking it again.")


def save_receipt(board_id, user, fields, photo, sample=False, reuse=False):
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        worker_board(conn, board_id, user)
        key = (board_id, user["id"], str(fields.request_key))
        existing = conn.execute("SELECT id FROM job_receipts WHERE board_id=? AND submitted_by=? AND request_key=?", key).fetchone()
        if existing:
            return {"id": existing["id"]}
        if reuse:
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
    demo = bool(user.get("demo_access"))
    with closing(connect()) as conn:
        worker_board(conn, board_id, user)
        if demo and conn.execute("""SELECT COUNT(*) AS c FROM job_receipts WHERE board_id=? AND sample=1
                                    AND created_at >= ?""", (board_id, date.today().isoformat())).fetchone()["c"] >= DEMO_DAILY_LIMIT:
            raise HTTPException(429, "This demo job has had a lot of photos today. Try again tomorrow.")
    # The app sends a multipart file with a known length. Bound the entire request before decoding.
    length = request.headers.get("content-length", "")
    if not length.isdigit() or int(length) > MAX_UPLOAD + 16384:
        raise HTTPException(413, "That photo is too big. Try taking it again.")
    async with request.form(max_files=1, max_fields=4) as form:
        photo = form.get("photo")
        if not isinstance(photo, UploadFile):
            raise HTTPException(422, "Snap a photo of the receipt first.")
        try:
            fields = ReceiptFields.model_validate({k: v for k, v in form.items() if k != "photo"})
        except ValidationError:
            raise HTTPException(422, "Add the store, the total and the date, then save.")
        data = await photo.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "That photo is too big. Try taking it again.")
    # Public demo uploads are kept as demo rows: visible to demo visitors, excluded from real spend.
    return save_receipt(board_id, user, fields, normalize_photo(data), sample=demo)


async def read_upload(request):
    length = request.headers.get("content-length", "")
    if not length.isdigit() or int(length) > MAX_UPLOAD + 16384:
        raise HTTPException(413, "That photo is too big. Try taking it again.")
    async with request.form(max_files=1, max_fields=1) as form:
        photo = form.get("photo")
        if not isinstance(photo, UploadFile):
            raise HTTPException(422, "Snap a photo of the receipt first.")
        data = await photo.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "That photo is too big. Try taking it again.")
    return data


@router.post("/scan")
async def scan(board_id: int, request: Request, user=Depends(current_user)):
    """Suggest store, total and date from a photo. Saves nothing."""
    with closing(connect()) as conn:
        worker_board(conn, board_id, user)
    if not receipt_ocr.available() and not receipt_ocr._key():
        raise HTTPException(503, "Receipt reading is not available on this server.")
    data = await read_upload(request)
    normalize_photo(data)  # same image checks as a saved receipt
    try:
        found = await run_in_threadpool(receipt_ocr.suggest, data)
    except Exception:
        found = None
    if not found:
        raise HTTPException(422, "Couldn't make that one out. Just type the details.")
    return found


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
    return save_receipt(board_id, user, fields, output.getvalue(), sample=True, reuse=True)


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
        totals = conn.execute(f"""SELECT COUNT(*) AS count,
                        COALESCE(SUM(CASE WHEN r.sample=0 OR ? THEN {EFFECTIVE} ELSE 0 END),0) AS total_cents
                        FROM job_receipts r WHERE board_id=?""" + extra,
                        (int(bool(user.get("demo_access"))), board_id, *args)).fetchone()
        rows = conn.execute(f"""SELECT r.id, r.vendor, {EFFECTIVE} AS amount_cents,
                               r.amount_cents AS original_cents, r.purchased_on, r.created_at, r.sample,
                               u.name AS submitted_by FROM job_receipts r JOIN users u ON u.id=r.submitted_by
                               WHERE r.board_id=?""" + extra + " ORDER BY r.id DESC LIMIT 100", (board_id, *args))
        return {**dict(totals), "items": [dict(r) for r in rows], "sample_only": bool(user.get("demo_access")),
                "can_adjust": user["role"] == "admin" and not user.get("demo_access")}


def adjustment_target(conn, board_id, receipt_id, user):
    if user.get("demo_access"):
        raise HTTPException(403, "Sign in as an office administrator to adjust receipts.")
    worker_board(conn, board_id, user)
    row = conn.execute(f"""SELECT {EFFECTIVE} AS amount_cents FROM job_receipts r
                           WHERE r.board_id=? AND r.id=? AND r.sample=0""",
                       (board_id, receipt_id)).fetchone()
    if not row:
        raise HTTPException(404, "Receipt not found.")
    return row


@router.get("/{receipt_id}/adjustments")
def history(board_id: int, receipt_id: int, user=Depends(admin)):
    with closing(connect()) as conn:
        adjustment_target(conn, board_id, receipt_id, user)
        return [dict(row) for row in conn.execute("""SELECT a.previous_cents, a.adjusted_cents,
                a.reason, a.created_at, u.name AS changed_by FROM receipt_adjustments a
                JOIN users u ON u.id=a.actor_id WHERE a.receipt_id=? ORDER BY a.id DESC""", (receipt_id,))]


@router.post("/{receipt_id}/adjustments")
def adjust(board_id: int, receipt_id: int, payload: Adjustment, user=Depends(admin)):
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(422, "Enter the reason for the change.")
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = adjustment_target(conn, board_id, receipt_id, user)
        key = str(payload.request_key)
        existing = conn.execute("""SELECT id, actor_id, previous_cents, adjusted_cents, reason
                                  FROM receipt_adjustments WHERE receipt_id=? AND request_key=?""",
                                (receipt_id, key)).fetchone()
        if existing:
            if (existing["actor_id"], existing["previous_cents"], existing["adjusted_cents"], existing["reason"]) != (
                    user["id"], payload.expected_cents, payload.amount_cents, reason):
                raise HTTPException(409, "This retry does not match the saved adjustment.")
            return {"id": existing["id"]}
        if row["amount_cents"] != payload.expected_cents:
            raise HTTPException(409, "Receipt changed. Refresh its amount before trying again.")
        if row["amount_cents"] == payload.amount_cents:
            raise HTTPException(422, "Enter a different amount.")
        event = conn.execute("""INSERT INTO receipt_adjustments
                              (receipt_id, actor_id, request_key, previous_cents, adjusted_cents, reason, created_at)
                              VALUES(?,?,?,?,?,?,?)""",
                             (receipt_id, user["id"], key, payload.expected_cents, payload.amount_cents, reason, now()))
        return {"id": event.lastrowid}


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
