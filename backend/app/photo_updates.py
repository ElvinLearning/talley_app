"""Field progress photos: an assigned worker attaches a photo and a short description
to a job. The office reviews them under that job. Timestamps are set by the server."""
from contextlib import closing
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field, ValidationError
from starlette.datastructures import UploadFile

from .auth import current_user
from .db import connect
from .estimating import StrictModel
from .receipts import MAX_UPLOAD, normalize_photo
from .workflow import now, worker_board

router = APIRouter(prefix="/api/work/{board_id}/updates")
LABEL = "progress photo"


class UpdateFields(StrictModel):
    request_key: UUID
    description: str = Field(min_length=1, max_length=280)


def visibility(user):
    # Workers see their own updates on jobs they are still assigned to; the office sees all.
    if user["role"] != "admin":
        return " AND p.submitted_by=?", (user["id"],)
    return "", ()


@router.post("", status_code=201)
async def upload(board_id: int, request: Request, user=Depends(current_user)):
    if user.get("demo_access"):
        raise HTTPException(403, "Sign in as a field worker to add a photo update.")
    with closing(connect()) as conn:
        worker_board(conn, board_id, user)
    length = request.headers.get("content-length", "")
    if not length.isdigit() or int(length) > MAX_UPLOAD + 16384:
        raise HTTPException(413, "Choose a photo under 6 MB.")
    async with request.form(max_files=1, max_fields=3) as form:
        photo = form.get("photo")
        if not isinstance(photo, UploadFile):
            raise HTTPException(422, "Attach a progress photo.")
        try:
            fields = UpdateFields.model_validate({k: v for k, v in form.items() if k != "photo"})
        except ValidationError:
            raise HTTPException(422, "Add a short description (280 characters or less).")
        description = fields.description.strip()
        if not description:
            raise HTTPException(422, "Add a short description (280 characters or less).")
        data = await photo.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "Choose a photo under 6 MB.")
    image = normalize_photo(data, LABEL)
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        worker_board(conn, board_id, user)  # recheck: assignment may have changed during upload
        key = (board_id, user["id"], str(fields.request_key))
        existing = conn.execute("""SELECT id FROM job_photo_updates
                                   WHERE board_id=? AND submitted_by=? AND request_key=?""", key).fetchone()
        if existing:
            return {"id": existing["id"]}
        stamp = now()
        row = conn.execute("""INSERT INTO job_photo_updates(board_id,submitted_by,request_key,description,created_at,photo)
                              VALUES(?,?,?,?,?,?)""", (*key, description, stamp, image))
        conn.execute("INSERT INTO activity(board_id,message,kind,created_at) VALUES(?,?,'update',?)",
                     (board_id, f"{user['name']} added a photo update: {description[:80]}", stamp))
        return {"id": row.lastrowid}


@router.get("")
def updates(board_id: int, user=Depends(current_user)):
    extra, args = visibility(user)
    with closing(connect()) as conn:
        worker_board(conn, board_id, user)
        count = conn.execute("SELECT COUNT(*) AS c FROM job_photo_updates p WHERE p.board_id=?" + extra,
                             (board_id, *args)).fetchone()["c"]
        rows = conn.execute("""SELECT p.id, p.description, p.created_at, u.name AS submitted_by
                               FROM job_photo_updates p JOIN users u ON u.id=p.submitted_by
                               WHERE p.board_id=?""" + extra + " ORDER BY p.id DESC LIMIT 100",
                            (board_id, *args))
        return {"count": count, "items": [dict(r) for r in rows],
                "can_add": not user.get("demo_access")}


@router.get("/{update_id}/photo")
def photo(board_id: int, update_id: int, user=Depends(current_user)):
    extra, args = visibility(user)
    with closing(connect()) as conn:
        worker_board(conn, board_id, user)
        row = conn.execute("SELECT photo FROM job_photo_updates p WHERE p.board_id=? AND p.id=?" + extra,
                           (board_id, update_id, *args)).fetchone()
    if not row:
        raise HTTPException(404, "Photo update not found")
    return Response(content=row["photo"], media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})
