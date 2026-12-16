# Private Talley pilot

Never import real data into the public walkthrough or convert its existing volume.
Use a separately approved private service with one replica, TLS and a dedicated
persistent volume. Set TALLEY_PRIVATE_MODE=1, COOKIE_SECURE=1 and an absolute
DATABASE_PATH, for example /data/talley-private.db. Disable DEMO_MODE,
DEMO_SKIP_LOGIN and SEED_LEGACY_DEMO; remove TALLEY_DEMO_PASSWORD.

From backend on the exact mounted volume, before startup, run
`python -m app.private_install init --username anthony.talley --name "Anthony Talley"`.
It strictly requires a new database file, applies migrations, and prompts
privately for a 16+ character password. Never store credentials in chat, command
arguments, logs, or Git. Start the isolated instance and verify signed-out API
requests are denied. Add only approved users using the office People screen or
`python -m app.private_install add --role worker --username USER --name "Name"`.
Use the approved password manager for delivery. To disable both a login and
its active sessions without deleting records, use
`python -m app.private_install revoke --username USER`.
Keep an approved recovery administrator; the last one cannot be revoked.

Before admitting real records, configure private, encrypted off-volume backups
with approved retention. Use SQLite online backup or a supported service-volume
snapshot, not a copy of the active SQLite file. Prove restore on a separate copy
rather than the original: run integrity_check and foreign_key_check; confirm
approved accounts, least-privilege roles, and receipt persistence. Run
`python -m app.private_install clear-sessions` before exposing the isolated
restore and replay revocations newer than the backup. Record restore results.
Do not send sign-in links until these gates pass; Google Calendar authorization,
customer messaging, and payment access are separate.
