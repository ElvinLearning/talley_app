"""Office-managed sign-ins for the team (office staff and field crew).

The office adds a person and gets a username and a temporary password to share.
A reset makes a new password and signs that person out everywhere.
Login-free demo visitors cannot use this.
"""
import re
import secrets
from contextlib import closing
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from .auth import admin, hash_password
from .db import connect
from .estimating import StrictModel

router = APIRouter(prefix="/api/people")
WORDS = ["oak", "pine", "brick", "stone", "level", "beam", "frame", "tile", "cedar", "maple", "steel", "slate",
         "chalk", "plank", "joist", "truss", "grout", "trim", "porch", "ridge"]


def office(user=Depends(admin)):
    if user.get("demo_access"):
        raise HTTPException(403, "Sign in as the office to add people.")
    return user


def temp_password():
    # Easy to read out or text: two words and four digits, e.g. cedar-joist-4821.
    return f"{secrets.choice(WORDS)}-{secrets.choice(WORDS)}-{secrets.randbelow(9000) + 1000}"


def make_username(conn, name):
    parts = re.sub(r"[^a-z ]", "", name.lower()).split()
    base = ".".join([parts[0], parts[-1]] if len(parts) > 1 else parts[:1]) or "user"
    username, n = base, 2
    while conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        username, n = f"{base}{n}", n + 1
    return username


class NewPerson(StrictModel):
    name: str = Field(min_length=2, max_length=80)
    role: Literal["admin", "worker"]
    phone: str = Field(default="", max_length=30)


@router.get("")
def people(user=Depends(office)):
    with closing(connect()) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, name, username, role FROM users WHERE username NOT LIKE '%.demo' ORDER BY role, name")]


@router.post("", status_code=201)
def add(payload: NewPerson, user=Depends(office)):
    name = " ".join(payload.name.split())
    if len(name) < 2:
        raise HTTPException(422, "Enter the person's name.")
    initials = "".join(w[0] for w in name.split()[:2]).upper()
    password = temp_password()
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        username = make_username(conn, name)
        team_id = conn.execute("INSERT INTO team(name,role,initials,color,phone) VALUES(?,?,?,'#6D2431',?)",
                               (name, payload.role, initials, payload.phone.strip())).lastrowid
        new_id = conn.execute("INSERT INTO users(username,name,role,password_hash,team_id) VALUES(?,?,?,?,?)",
                              (username, name, payload.role, hash_password(password), team_id)).lastrowid
    return {"id": new_id, "name": name, "username": username, "password": password, "role": payload.role}


@router.post("/{person_id}/reset")
def reset(person_id: int, user=Depends(office)):
    password = temp_password()
    with closing(connect()) as conn, conn:
        row = conn.execute("SELECT id, name, username, role FROM users WHERE id=? AND username NOT LIKE '%.demo'",
                           (person_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Person not found.")
        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), person_id))
        conn.execute("DELETE FROM sessions WHERE user_id=?", (person_id,))
    return {**dict(row), "password": password}
