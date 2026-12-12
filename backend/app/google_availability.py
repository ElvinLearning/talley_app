"""Optional, read-only Google Calendar availability for Talley office approvals."""
import os
from datetime import datetime, timezone

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"
FREEBUSY_URL = "https://www.googleapis.com/calendar/v3/freeBusy"


def required():
    return os.getenv("TALLEY_GOOGLE_AVAILABILITY_REQUIRED") == "1"


def google_availability(start, duration, demo=False):
    if demo or not required():
        return "not_connected"
    calendar, client, secret, refresh = [
        os.getenv("TALLEY_GOOGLE_" + suffix, "").strip()
        for suffix in ("CALENDAR_ID", "CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")
    ]
    if not all((calendar, client, secret, refresh)):
        return "unavailable"

    def utc(value):
        return datetime.fromtimestamp(value, timezone.utc).isoformat()

    try:
        with httpx.Client(timeout=3.0, follow_redirects=False) as api:
            auth = api.post(TOKEN_URL, data={"grant_type": "refresh_token", "refresh_token": refresh,
                                            "client_id": client, "client_secret": secret})
            auth.raise_for_status()
            token = auth.json()["access_token"]
            response = api.post(FREEBUSY_URL, headers={"Authorization": f"Bearer {token}"},
                                json={"timeMin": utc(start), "timeMax": utc(start + duration * 60),
                                      "items": [{"id": calendar}]})
            response.raise_for_status()
            result = response.json()["calendars"][calendar]
            if result.get("errors") or not isinstance(result.get("busy"), list):
                return "unavailable"
            return "busy" if result["busy"] else "open"
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return "unavailable"
