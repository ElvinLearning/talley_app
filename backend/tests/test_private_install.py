import sqlite3
from contextlib import closing
import pytest
from fastapi.testclient import TestClient
from app import db
from app.main import public_app
from app.private_install import account, revoke, validate_startup

P = "synthetic-password-0000"
H = {"x-talley-request": "1"}

def test_isolated_accounts_restore(tmp_path, monkeypatch):
    path = tmp_path / "private.db"
    monkeypatch.setattr(db, "DB_PATH", str(path))
    monkeypatch.setenv("DATABASE_PATH", str(path))
    monkeypatch.setenv("COOKIE_SECURE", "1")
    monkeypatch.setenv("TALLEY_PRIVATE_MODE", "1")
    for name in ("DEMO_MODE", "DEMO_SKIP_LOGIN", "SEED_LEGACY_DEMO", "TALLEY_DEMO_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="offline"):
        validate_startup()
    path.touch()
    with pytest.raises(RuntimeError, match="not initialized"):
        validate_startup()
    with pytest.raises(FileExistsError):
        account("test.owner", "Test Owner", P, "admin", bootstrap=True)
    path.unlink()
    with monkeypatch.context() as m:
        m.setenv("DEMO_SKIP_LOGIN", "1")
        with pytest.raises(RuntimeError, match="demo settings disabled"):
            account("test.owner", "Test Owner", P, "admin", bootstrap=True)
    assert not path.exists()
    account("test.owner", "Test Owner", P, "admin", bootstrap=True)
    account("test.worker", "Test Worker", P, "worker")
    with monkeypatch.context() as m:
        m.delenv("TALLEY_PRIVATE_MODE")
        with pytest.raises(RuntimeError, match="cannot be opened"):
            validate_startup()

    def login(client, role):
        return client.post("/api/auth/login", headers=H,
                           json={"username": "test."+role, "password": P})

    with TestClient(public_app, base_url="https://testserver") as client:
        assert client.get("/api/auth/me").status_code == 401
        owner = login(client, "owner")
        assert owner.json()["role"] == "admin"
        assert "secure" in owner.headers["set-cookie"].lower()
        assert login(client, "worker").json()["role"] == "worker"
        assert client.get("/api/people").status_code == 403
        revoke("test.worker")
        assert client.get("/api/auth/me").status_code == 401
        assert login(client, "worker").status_code == 401
        with pytest.raises(ValueError, match="last active"):
            revoke("test.owner")
    backup = tmp_path / "backup.db"
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(backup)) as copy:
        source.backup(copy)
        assert copy.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not copy.execute("PRAGMA foreign_key_check").fetchall()
        assert copy.execute("SELECT COUNT(*) FROM customers").fetchone() == (0,)
    monkeypatch.setattr(db, "DB_PATH", str(backup))
    monkeypatch.setenv("DATABASE_PATH", str(backup))
    with TestClient(public_app, base_url="https://testserver") as restored:
        assert login(restored, "owner").status_code == 200
        assert login(restored, "worker").status_code == 401
