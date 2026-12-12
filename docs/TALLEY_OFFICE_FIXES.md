# Talley office workflow release

- Brand-new estimates default to a combined 22.5% overhead and profit rate. This does not reprice saved estimates or revisions, and leaves existing tax and line-rounding behavior intact. Verify tax treatment and rounding with Anthony before quoting.
- A signed-in administrator can adjust the effective amount on a non-sample job receipt. Enter the remaining amount after a partial return or 0 to void it. The original photo and amount remain, with actor, reason, date and before/after values in history. Demo sample receipts do not count toward a signed-in job’s spend. Verify the phone capture and office total on a clean synthetic job before going live.
- Homeowners request a 30-minute slot. The office approves only after checking availability, then confirms with the customer directly. No customer email or Google Calendar event is created by this release.

## Google Calendar, private installation only

Confirm the exact calendar with Anthony. Use the authorized account that can see its availability and an OAuth integration consented with the Google Calendar `calendar.events.freebusy` scope. Together with the client credentials, store the authorized refresh token only as a server secret. Use the approved calendar ID, never a browser-supplied ID. Official API: https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query.

Set `TALLEY_GOOGLE_CALENDAR_ID`, `TALLEY_GOOGLE_CLIENT_ID`, `TALLEY_GOOGLE_CLIENT_SECRET`, and `TALLEY_GOOGLE_REFRESH_TOKEN` server-side; enable `TALLEY_GOOGLE_AVAILABILITY_REQUIRED=1` only on the private instance. The public demo should remain disconnected. If Google reports a conflict or cannot confirm availability, office approval is blocked and the request remains pending. No event details are retrieved. Check a controlled busy and open half hour before relying on it. This check is not a Google reservation; the office still owns the calendar entry and the customer follow-up.

Before deploying the additive receipt migration to any real-data instance, verify a recoverable backup and the correct mounted SQLite volume. Roll back the app version if needed; the new adjustment table is additive, so do not drop it or overwrite any existing database.
