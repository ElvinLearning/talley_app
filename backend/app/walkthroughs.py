import hashlib
import os
import re
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AwareDatetime, Field

from .auth import admin
from .calendar import add_meeting
from .db import connect
from .estimating import StrictModel
from .google_availability import required as google_approval_mode
from .workflow import now

router = APIRouter(prefix="/api")
SAMPLE = dict(name="Jordan Example", email="jordan@example.test", phone="215-555-0142",
              address="100 Example Street, Philadelphia, PA", scope="Replace the kitchen cabinets and update the lighting.")
ProjectType = Literal["Kitchen", "Bathroom", "Addition", "Whole property", "Other"]
Timing = Literal["As soon as possible", "Within 3 months", "3–6 months", "Planning ahead"]
Budget = Literal["Under $10,000", "$10,000–$50,000", "$50,000+", "Still deciding"]


def open_demo():
    return os.getenv("DEMO_MODE") == "1" and os.getenv("DEMO_SKIP_LOGIN") == "1"


class Inquiry(StrictModel):
    request_key: UUID
    name: str = Field(min_length=1, max_length=160)
    email: str = Field(max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    phone: str = Field(default="", max_length=40)
    address: str = Field(min_length=5, max_length=300)
    scope: str = Field(min_length=10, max_length=2500)
    visit_start: AwareDatetime | None = None
    project_type: ProjectType
    timeline: Timing
    budget: Budget


class Settings(StrictModel):
    booking_url: str = Field(max_length=1500)


def valid_booking_url(url):
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.username or parts.password or parts.port or parts.fragment:
            return False
        patterns = {"calendar.app.google": r"/[\w-]+/?",
                    "calendar.google.com": r"/calendar/(?:u/\d+/)?appointments/schedules/[\w-]+/?",
                    "calendly.com": r"/[\w-]+(?:/[\w-]+)?/?"}
        return bool(re.fullmatch(patterns.get(parts.hostname, r"(?!)"), parts.path))
    except ValueError:
        return False


def booking_url(conn):
    row = conn.execute("SELECT booking_url FROM walkthrough_settings WHERE id=1").fetchone()
    url = row[0] if row else os.getenv("TALLEY_WALKTHROUGH_BOOKING_URL", "").strip()
    return url if valid_booking_url(url) else ""


@router.get("/public/walkthrough")
def public_form():
    return {"demo": open_demo(), "sample": SAMPLE if open_demo() else None}


@router.post("/public/walkthrough", status_code=201)
def submit(inquiry: Inquiry, request: Request):
    key = str(inquiry.request_key)
    demo = open_demo()
    contact = SAMPLE if demo else inquiry.model_dump()
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        result = {"booking_url": "" if demo or google_approval_mode() else booking_url(conn), "demo": demo}
        if conn.execute("SELECT 1 FROM walkthrough_requests WHERE request_key=?", (key,)).fetchone():
            return result
        client_hash = hashlib.sha256((request.client.host if request.client else "local").encode()).hexdigest()
        since = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
        if conn.execute("SELECT count(*) FROM walkthrough_requests WHERE client_hash=? AND created_at>=?",
                        (client_hash, since)).fetchone()[0] >= 20:
            raise HTTPException(429, "Too many requests. Please try again later.")
        stamp = now()
        customer = conn.execute("INSERT INTO customers(name, contact, email, phone, created_at) VALUES(?,?,?,?,?)",
                                (contact["name"], contact["name"], contact["email"], contact["phone"], stamp)).lastrowid
        scope = f'{contact["scope"]}\n\nTarget timeline: {inquiry.timeline}\nBudget range: {inquiry.budget}'
        job = conn.execute("""INSERT INTO jobs(customer_id,name,address,scope,status,created_at,updated_at)
                              VALUES(?,?,?,?,'lead',?,?)""",
                           (customer, f"Walkthrough · {inquiry.project_type}", contact["address"], scope, stamp, stamp)).lastrowid
        if inquiry.visit_start:
            add_meeting(conn, "visit:" + key, f"{inquiry.project_type} walkthrough", inquiry.visit_start, 30,
                        contact["address"], "", "requested", job)
        conn.execute("INSERT INTO walkthrough_requests VALUES (?,?,?,?)", (key, job, client_hash, stamp))
        return result


@router.get("/walkthroughs", dependencies=[Depends(admin)])
def office():
    with closing(connect()) as conn:
        rows = conn.execute("""SELECT j.id, j.name, j.address, c.name AS contact, r.created_at
                               FROM walkthrough_requests r JOIN jobs j ON r.job_id=j.id
                               JOIN customers c ON j.customer_id=c.id ORDER BY j.id DESC LIMIT 30""")
        return {"requests": [dict(row) for row in rows], "booking_url": booking_url(conn), "demo": open_demo()}


@router.put("/walkthroughs/settings", dependencies=[Depends(admin)])
def save_settings(settings: Settings):
    if open_demo():
        raise HTTPException(403, "Calendar settings are managed in the private workspace.")
    if settings.booking_url and not valid_booking_url(settings.booking_url):
        raise HTTPException(422, "Enter a Google appointment schedule or Calendly booking link.")
    with closing(connect()) as conn, conn:
        conn.execute("INSERT OR REPLACE INTO walkthrough_settings VALUES(1,?)", (settings.booking_url,))
    return {"booking_url": settings.booking_url}
