from contextlib import closing
from datetime import date, datetime, time, timezone
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, Field

from .auth import admin
from .db import connect
from .estimating import StrictModel
from .google_availability import google_availability

router = APIRouter(prefix="/api/calendar", dependencies=[Depends(admin)])
EASTERN = ZoneInfo("America/New_York")
COLUMNS = "id, title, starts_at, duration_minutes, location, notes, status, job_id"


class Meeting(StrictModel):
    request_key: UUID
    title: str = Field(min_length=1, max_length=140)
    starts_at: AwareDatetime
    duration_minutes: int = Field(ge=5, le=480)
    location: str = Field(default="", max_length=300)
    notes: str = Field(default="", max_length=1200)


class MeetingAction(StrictModel):
    status: Literal["scheduled", "cancelled"]


def assert_available(conn, starts_at, duration, except_id=0):
    occupied = conn.execute("""SELECT 1 FROM calendar_meetings WHERE status='scheduled' AND id<>?
                               AND starts_at < ? AND starts_at + duration_minutes*60 > ? LIMIT 1""",
                            (except_id, starts_at + duration * 60, starts_at)).fetchone()
    if occupied:
        raise HTTPException(409, "That time overlaps a scheduled meeting. Please choose another time.")


def add_meeting(conn, key, title, start, duration, location, notes, status, job_id=None):
    existing = conn.execute(f"SELECT {COLUMNS} FROM calendar_meetings WHERE request_key=?", (key,)).fetchone()
    if existing:
        return dict(existing)
    if start <= datetime.now(timezone.utc):
        raise HTTPException(422, "Choose a future meeting time.")
    ts = int(start.timestamp())
    assert_available(conn, ts, duration)
    row = conn.execute("""INSERT INTO calendar_meetings
        (request_key,title,starts_at,duration_minutes,location,notes,status,job_id)
        VALUES(?,?,?,?,?,?,?,?)""", (key, title, ts, duration, location, notes, status, job_id))
    return dict(conn.execute(f"SELECT {COLUMNS} FROM calendar_meetings WHERE id=?", (row.lastrowid,)).fetchone())


@router.get("")
def meetings(start: date, end: date):
    if not 0 < (end - start).days <= 62:
        raise HTTPException(422, "Choose a calendar range of 1 to 62 days.")
    bounds = tuple(int(datetime.combine(day, time.min, EASTERN).timestamp()) for day in (start, end))
    with closing(connect()) as conn:
        return [dict(row) for row in conn.execute(
            f"SELECT {COLUMNS} FROM calendar_meetings WHERE starts_at>=? AND starts_at<? ORDER BY starts_at,id", bounds)]


@router.get("/upcoming")
def upcoming(limit: int = Query(default=3, ge=1, le=12)):
    with closing(connect()) as conn:
        return [dict(row) for row in conn.execute(
            f"""SELECT {COLUMNS} FROM calendar_meetings WHERE status<>'cancelled' AND starts_at + duration_minutes*60>?
                ORDER BY starts_at,id LIMIT ?""", (int(datetime.now(timezone.utc).timestamp()), limit))]


@router.post("", status_code=201)
def create(meeting: Meeting):
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        return add_meeting(conn, "office:" + str(meeting.request_key), meeting.title, meeting.starts_at,
                           meeting.duration_minutes, meeting.location, meeting.notes, "scheduled")


def meeting_for_google(meeting_id):
    with closing(connect()) as conn:
        row = conn.execute(f"SELECT {COLUMNS} FROM calendar_meetings WHERE id=?", (meeting_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Meeting not found.")
        return dict(row)


@router.get("/{meeting_id}/availability")
def check_google(meeting_id: int, user=Depends(admin)):
    row = meeting_for_google(meeting_id)
    if row["status"] != "requested" or row["starts_at"] <= datetime.now(timezone.utc).timestamp():
        raise HTTPException(409, "Only future, pending requests can be checked.")
    return {"status": google_availability(row["starts_at"], row["duration_minutes"], user.get("demo_access"))}


@router.patch("/{meeting_id}")
def change_status(meeting_id: int, action: MeetingAction, user=Depends(admin)):
    if action.status == "scheduled":
        before = meeting_for_google(meeting_id)
        if before["status"] == "requested" and before["starts_at"] > datetime.now(timezone.utc).timestamp():
            state = google_availability(before["starts_at"], before["duration_minutes"], user.get("demo_access"))
            if state == "busy":
                raise HTTPException(409, "Google Calendar shows this time as busy. Request a different time.")
            if state == "unavailable":
                raise HTTPException(503, "Google Calendar could not be checked. The request remains pending.")
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(f"SELECT {COLUMNS} FROM calendar_meetings WHERE id=?", (meeting_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Meeting not found.")
        if row["status"] == action.status:
            return dict(row)
        if action.status == "scheduled":
            if row["status"] != "requested" or row["starts_at"] <= datetime.now(timezone.utc).timestamp():
                raise HTTPException(409, "Only a future, pending request can be confirmed.")
            assert_available(conn, row["starts_at"], row["duration_minutes"], meeting_id)
        conn.execute("UPDATE calendar_meetings SET status=? WHERE id=?", (action.status, meeting_id))
        return {**dict(row), "status": action.status}
