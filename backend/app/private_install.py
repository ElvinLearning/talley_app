"""Explicit, isolated private Talley installation; no network or emailed credentials."""
import argparse
from contextlib import closing
import getpass
import os
from pathlib import Path
import re
from sqlite3 import connect as sqlite_connect
import sys

from .db import connect, init_db

MARKER = "private_installation"
FLAGS = ("DEMO_MODE", "DEMO_SKIP_LOGIN", "SEED_LEGACY_DEMO")


def private_mode():
    return os.environ.get("TALLEY_PRIVATE_MODE") == "1"


def require_private_config():
    path = Path(os.environ.get("DATABASE_PATH", ""))
    if not private_mode() or not path.is_absolute() or path.is_symlink():
        raise RuntimeError("Use private mode and an explicit absolute database path.")
    if os.environ.get("COOKIE_SECURE", "1") != "1" or any(
        os.environ.get(name, "0") != "0" for name in FLAGS
    ) or os.environ.get("TALLEY_DEMO_PASSWORD"):
        raise RuntimeError("Private mode requires secure cookies and all demo settings disabled.")
    return path


def validate_startup():
    from . import db
    configured = os.environ.get("TALLEY_PRIVATE_MODE", "0")
    if configured not in {"0", "1"}:
        raise RuntimeError("TALLEY_PRIVATE_MODE must be 0 or 1.")
    path = require_private_config() if private_mode() else Path(db.DB_PATH)
    if private_mode() and path.resolve() != Path(db.DB_PATH).resolve():
        raise RuntimeError("Private database path differs from the configured storage path.")
    if not path.is_file():
        if private_mode():
            raise RuntimeError("Initialize a dedicated private database offline first.")
        return
    with closing(sqlite_connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as dbfile:
        installed = dbfile.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (MARKER,)
        ).fetchone()
        if not private_mode():
            if installed:
                raise RuntimeError("A private database cannot be opened outside private mode.")
            return
        if not installed or not dbfile.execute(
            "SELECT 1 FROM private_installation WHERE id=1"
        ).fetchone():
            raise RuntimeError("The selected database was not initialized as private.")
        if dbfile.execute("SELECT 1 FROM users WHERE lower(username) LIKE '%.demo'").fetchone():
            raise RuntimeError("Demo accounts cannot exist in private storage.")
        if not dbfile.execute(
            "SELECT 1 FROM users WHERE role='admin' AND id NOT IN (SELECT user_id FROM private_revoked_users)"
        ).fetchone():
            raise RuntimeError("No active private administrator is available.")


def revoked(dbfile, user_id):
    return private_mode() and dbfile.execute(
        "SELECT 1 FROM private_revoked_users WHERE user_id=?", (user_id,)
    ).fetchone() is not None


def account(username, name, password, role, *, bootstrap=False):
    from .auth import hash_password
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,63}", username) or username.endswith(".demo"):
        raise ValueError("Use a lowercase named login, 3–64 characters, with no .demo suffix.")
    name = " ".join(name.split())
    if not 2 <= len(name) <= 80 or not 16 <= len(password) <= 128 or role not in {"admin", "worker"}:
        raise ValueError("Supply a name, a 16–128 character password, and a supported role.")
    path = require_private_config()
    if bootstrap:
        if role != "admin":
            raise ValueError("Initialize with a named administrator.")
        # Never turn a demo, legacy, or pre-existing database into private storage.
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        init_db()
        from .bootstrap import initialize
        initialize()
    else:
        validate_startup()

    with closing(connect()) as dbfile, dbfile:
        dbfile.execute("BEGIN IMMEDIATE")
        initials = "".join(word[0].upper() for word in name.split()[:2])
        team_id = dbfile.execute(
            "INSERT INTO team(name,role,initials,color,phone) VALUES (?,?,?,'#6D2431','')",
            (name, role, initials),
        ).lastrowid
        dbfile.execute("INSERT INTO users(username,name,role,password_hash,team_id) VALUES (?,?,?,?,?)",
                       (username, name, role, hash_password(password), team_id))
        if bootstrap:
            dbfile.execute("CREATE TABLE private_installation(id INTEGER PRIMARY KEY CHECK(id=1))")
            dbfile.execute("INSERT INTO private_installation VALUES(1)")
            dbfile.execute("""CREATE TABLE private_revoked_users(
                user_id INTEGER PRIMARY KEY REFERENCES users(id)
            )""")


def revoke(username):
    validate_startup()
    with closing(connect()) as dbfile, dbfile:
        dbfile.execute("BEGIN IMMEDIATE")
        user = dbfile.execute("SELECT id,role FROM users WHERE username=?", (username,)).fetchone()
        if not user:
            raise ValueError("Named account not found.")
        if user["role"] == "admin" and not dbfile.execute(
            """SELECT 1 FROM users WHERE role='admin' AND id<>?
               AND id NOT IN (SELECT user_id FROM private_revoked_users)""", (user["id"],)
        ).fetchone():
            raise ValueError("Cannot revoke the last active administrator.")
        dbfile.execute("INSERT OR IGNORE INTO private_revoked_users VALUES(?)", (user["id"],))
        dbfile.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["init", "add", "revoke", "clear-sessions"])
    cli.add_argument("--username")
    cli.add_argument("--name")
    cli.add_argument("--role", choices=["admin", "worker"], default="admin")
    args = cli.parse_args()
    require_private_config()
    if args.action == "clear-sessions":
        validate_startup()
        with closing(connect()) as dbfile, dbfile:
            dbfile.execute("DELETE FROM sessions")
    elif not args.username:
        cli.error("--username is required")
    elif args.action == "revoke":
        revoke(args.username)
    else:
        if not args.name or not sys.stdin.isatty() or not sys.stderr.isatty():
            cli.error("--name and an interactive private terminal are required")
        password = getpass.getpass("New password: ")
        if password != getpass.getpass("Confirm password: "):
            cli.error("Passwords do not match")
        account(args.username, args.name, password, args.role, bootstrap=args.action == "init")
    print("Private installation action complete.")


if __name__ == "__main__":
    main()
