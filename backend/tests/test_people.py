from test_workflow import client, login  # noqa: F401
from app import db  # noqa: F401


def test_office_adds_people_who_can_sign_in_and_resets_revoke_sessions(client, monkeypatch):
    r = client.post("/api/people", json={"name": "Howard  Stockley", "role": "admin", "phone": "215-555-0101"})
    assert r.status_code == 201, r.text
    howard = r.json()
    assert howard["username"] == "howard.stockley" and len(howard["password"]) >= 12
    crew = client.post("/api/people", json={"name": "Mike Rivera", "role": "worker"}).json()
    assert client.post("/api/people", json={"name": "Mike Rivera", "role": "worker"}).json()["username"] == "mike.rivera2"
    assert {p["username"] for p in client.get("/api/people").json()} == {"howard.stockley", "mike.rivera", "mike.rivera2"}
    assert any(w["name"] == "Mike Rivera" for w in client.get("/api/workers").json())

    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"username": "mike.rivera", "password": crew["password"]}).status_code == 200
    assert client.get("/api/people").status_code == 403  # crew cannot manage logins
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"username": "howard.stockley", "password": howard["password"]}).status_code == 200
    fresh = client.post(f"/api/people/{crew['id']}/reset").json()["password"]
    assert fresh != crew["password"]
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"username": "mike.rivera", "password": crew["password"]}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "mike.rivera", "password": fresh}).status_code == 200


def test_public_demo_cannot_add_people(client, monkeypatch):
    client.cookies.clear()
    monkeypatch.setenv("DEMO_SKIP_LOGIN", "1")
    assert client.post("/api/people", json={"name": "Someone Else", "role": "admin"}).status_code == 403
    assert client.get("/api/people").status_code == 403
