import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import pytest
from fastapi.testclient import TestClient
from app import db
from app.main import app
from app.estimating import EstimateIn, calculate

PASSWORD = "Synthetic-test-only!"
HEADERS = {"X-Talley-Request": "1"}

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("TALLEY_DEMO_PASSWORD", PASSWORD)
    monkeypatch.setenv("COOKIE_SECURE", "0")
    with TestClient(app, headers=HEADERS) as c:
        login(c)
        yield c

def login(client, username="admin.demo"):
    r = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text

def fixture_job(client):
    c = client.post("/api/customers", json={"name":"Demo Customer","contact":"Demo Contact","email":"demo@example.test","phone":"215-555-0100"})
    assert c.status_code == 201, c.text
    j = client.post("/api/jobs", json={"customer_id":c.json()["id"],"name":"Demo Kitchen","address":"100 Example Street, Philadelphia","scope":"Synthetic kitchen scope"})
    assert j.status_code == 201, j.text
    return j.json()

def pricing(version=1):
    return dict(version=version, markup_percent="20",tax_percent="6",tax_basis="materials",notes="Demo only",
        sections=[dict(name="Kitchen", lines=[
            dict(description="Install",kind="labor",quantity="8",unit="hour",unit_cost="65"),
            dict(description="Tile",kind="material",quantity="100",unit="sq ft",unit_cost="3.25"),
            dict(description="Electrical",kind="subcontractor",quantity="1",unit="allowance",unit_cost="250")
        ])])

def saved(client):
    j = fixture_job(client)
    e = client.post(f"/api/jobs/{j['id']}/estimates").json()
    r = client.put(f"/api/estimates/{e['id']}",json=pricing())
    assert r.status_code == 200, r.text
    return j, r.json()

def approved(client):
    j,e=saved(client)
    r=client.post(f"/api/estimates/{e['id']}/approve",json={"version":e["version"],"approved_by":"Demo customer","note":"Synthetic approval for test"})
    assert r.status_code == 200, r.text
    return j,r.json()

def test_calculation_rounding_and_tax():
    d=calculate(EstimateIn(**pricing()))
    assert d["totals"] == dict(cost_cents=109500,markup_cents=21900,subtotal_cents=131400,taxable_cents=39000,tax_cents=2340,total_cents=133740)
    p=pricing()
    p["sections"][0]["lines"]=[dict(description="Half cent",kind="material",quantity=".005",unit="unit",unit_cost="1")]
    p["markup_percent"]="50";p["tax_percent"]="25";p["tax_basis"]="all"
    t=calculate(EstimateIn(**p))["totals"]
    assert t["cost_cents"] == 1 and t["markup_cents"] == 1 and t["tax_cents"] == 1 and t["total_cents"] == 3
    p["tax_basis"]="none"
    assert calculate(EstimateIn(**p))["totals"]["tax_cents"] == 0

def test_full_flow_persists_and_preview_redacts(client):
    j,e=saved(client)
    assert client.get(f"/api/estimates/{e['id']}").json() == e
    preview=client.get(f"/api/estimates/{e['id']}/preview").json()
    text=json.dumps(preview)
    assert "unit_cost" not in text and "markup" not in text and "cost_cents" not in text
    assert preview["document"]["totals"]["total_cents"] == 133740
    client.post(f"/api/estimates/{e['id']}/approve",json={"version":2,"approved_by":"Customer","note":"Demo"})
    converted=client.post(f"/api/estimates/{e['id']}/convert").json()
    board=client.get(f"/api/boards/{converted['board_id']}").json()
    assert board["name"] == j["name"] and board["address"] == j["address"] and board["client"] == j["customer"]["name"]
    assert board["contract_value"] == 1337.4
    detail=client.get(f"/api/jobs/{j['id']}").json()
    assert detail["project"]["budget_cents"] == 109500
    # Reinitialize the application/database to exercise persistence, not browser state.
    from app.bootstrap import initialize
    db.init_db(); initialize()
    assert client.get(f"/api/jobs/{j['id']}").json()["project"] == detail["project"]

def test_concurrent_conversion_and_revision_do_not_duplicate(client):
    j,e=approved(client)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda _: client.post(f"/api/estimates/{e['id']}/convert").json(), range(8)))
    assert len({r["board_id"] for r in results}) == 1
    assert sum(r["created"] for r in results) == 1
    revision=client.post(f"/api/jobs/{j['id']}/estimates").json()
    assert revision["revision"] == 2
    assert client.post(f"/api/jobs/{j['id']}/estimates").json()["id"] == revision["id"]
    revised=pricing();revised["sections"][0]["lines"][0]["unit_cost"]="70";revised["scope"]="Revised scope including backsplash"
    client.put(f"/api/estimates/{revision['id']}",json=revised)
    client.post(f"/api/estimates/{revision['id']}/approve",json={"version":2,"approved_by":"Customer","note":"Revised demo"})
    assert client.post(f"/api/estimates/{revision['id']}/convert").json()["board_id"] == results[0]["board_id"]
    assert client.get(f"/api/estimates/{e['id']}").json() == e
    assert client.get(f"/api/estimates/{revision['id']}").json()["document"]["job"]["scope"] == revised["scope"]
    assert client.get(f"/api/jobs/{j['id']}").json()["project"]["scope"] == "Synthetic kitchen scope"
    assert client.get(f"/api/jobs/{j['id']}").json()["project"]["budget_cents"] == 109500
    assert client.delete(f"/api/boards/{results[0]['board_id']}").status_code == 409

def test_approval_and_concurrency_guards(client):
    _,e=saved(client)
    assert client.put(f"/api/estimates/{e['id']}",json=pricing(1)).status_code == 409
    assert client.post(f"/api/estimates/{e['id']}/convert").status_code == 409
    assert client.post(f"/api/estimates/{e['id']}/approve",json={"version":1,"approved_by":"C","note":"Demo"}).status_code == 409
    client.post(f"/api/estimates/{e['id']}/approve",json={"version":2,"approved_by":"C","note":"Demo"})
    assert client.put(f"/api/estimates/{e['id']}",json=pricing(3)).status_code == 409
    with closing(db.connect()) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE estimates SET document='{}' WHERE id=?",(e["id"],))

def test_worker_isolation_and_cost_restrictions(client):
    j,e=approved(client)
    bid=client.post(f"/api/estimates/{e['id']}/convert").json()["board_id"]
    group=client.get(f"/api/boards/{bid}").json()["groups"][0]["id"]
    workers=client.get("/api/workers").json()
    worker=next(w for w in workers if w["name"]=="Demo field worker")
    client.put(f"/api/boards/{bid}/assignments",json={"user_ids":[worker["id"]]})
    task=client.post(f"/api/groups/{group}/items",json={"name":"Measure site","owner":worker["name"],"due_date":"2026-11-20","cost":500}).json()
    other_task=client.post(f"/api/groups/{group}/items",json={"name":"Admin review","owner":"Demo administrator","cost":100}).json()
    assert "Measure site" in client.get(f"/api/jobs/{j['id']}").json()["next_action"]
    login(client,"worker.demo")
    for path in ["/boards",f"/boards/{bid}","/team","/overview","/customers","/jobs","/workers",f"/estimates/{e['id']}",f"/estimates/{e['id']}/preview"]:
        assert client.get("/api"+path).status_code == 403, path
    assert client.patch(f"/api/items/{task['id']}",json={"cost":0}).status_code == 403
    assert client.post(f"/api/estimates/{e['id']}/convert").status_code == 403
    body=client.get("/api/work").json()
    assert len(body)==1
    assert not any(k in json.dumps(body) for k in ["cost","budget","markup","contract_value"])
    assert client.patch(f"/api/work/{bid}/tasks/{task['id']}",json={"status":"done","notes":"Completed demo"}).status_code == 200
    assert client.patch(f"/api/work/{bid}/tasks/{other_task['id']}",json={"status":"done","notes":""}).status_code == 403
    assert client.patch(f"/api/work/{bid}/tasks/{task['id']}",json={"status":"done","notes":"","cost":100}).status_code == 422
    assert client.get(f"/api/work/{bid+1}").status_code == 404
    login(client,"other.demo")
    assert client.get("/api/work").json() == []
    assert client.get(f"/api/work/{bid}").status_code == 404
    login(client)
    client.put(f"/api/boards/{bid}/assignments",json={"user_ids":[]})
    login(client,"worker.demo")
    assert client.get(f"/api/work/{bid}").status_code == 404

@pytest.mark.parametrize("field,value", [("quantity","-1"),("quantity","0"),("unit_cost","NaN"),("unit_cost","1.001")])
def test_invalid_pricing(client,field,value):
    _,e=saved(client)
    p=pricing(2);p["sections"][0]["lines"][0][field]=value
    assert client.put(f"/api/estimates/{e['id']}",json=p).status_code == 422

def test_sessions_csrf_logout_and_expiry(client):
    assert client.post("/api/jobs",json={},headers={"X-Talley-Request":""}).status_code == 403
    # Pricing data is never cacheable; a missing asset must not be cached as permanent.
    assert client.get("/api/jobs").headers["cache-control"] == "no-store"
    assert client.get("/assets/missing.js").headers["cache-control"] == "no-cache"
    client.post("/api/auth/logout")
    assert client.get("/api/jobs").status_code == 401
    login(client)
    with closing(db.connect()) as conn,conn:
        conn.execute("UPDATE sessions SET expires_at=0")
    assert client.get("/api/jobs").status_code == 401
    for _ in range(5):
        assert client.post("/api/auth/login",json={"username":"admin.demo","password":"wrong"}).status_code == 401
    assert client.post("/api/auth/login",json={"username":"admin.demo","password":PASSWORD}).status_code == 429

def test_old_board_migration_is_additive(client):
    board=client.post("/api/boards",json={"name":"Existing legacy board","contract_value":2000}).json()
    from app.bootstrap import initialize
    initialize(); initialize()
    assert client.get(f"/api/boards/{board['id']}").json()["contract_value"] == 2000

def test_status_cannot_bypass_approval_and_can_resume_project(client):
    j,e=saved(client)
    assert client.patch(f"/api/jobs/{j['id']}/status",json={"status":"active"}).status_code == 409
    client.post(f"/api/estimates/{e['id']}/approve",json={"version":2,"approved_by":"C","note":"Demo"})
    client.post(f"/api/estimates/{e['id']}/convert")
    for status in ("on_hold","active","complete"):
        assert client.patch(f"/api/jobs/{j['id']}/status",json={"status":status}).json()["status"] == status

def test_job_list_is_structured_for_the_workspace(client):
    j,e=approved(client)
    listed=next(x for x in client.get("/api/jobs").json() if x["id"]==j["id"])
    assert listed["next"]["kind"] == "convert" and listed["next"]["estimate_id"] == e["id"]
    assert listed["estimates"][0]["total_cents"] == 133740 and listed["tasks"] is None
    bid=client.post(f"/api/estimates/{e['id']}/convert").json()["board_id"]
    assert client.get(f"/api/jobs/{j['id']}").json()["next"]["kind"] == "plan"
    group=client.get(f"/api/boards/{bid}").json()["groups"][0]["id"]
    client.post(f"/api/groups/{group}/items",json={"name":"Later task","owner":"Demo field worker","due_date":"2026-12-01"})
    stuck=client.post(f"/api/groups/{group}/items",json={"name":"Waiting on permit","status":"blocked"}).json()
    finished=client.post(f"/api/groups/{group}/items",json={"name":"Walkthrough","status":"done"}).json()
    listed=next(x for x in client.get("/api/jobs").json() if x["id"]==j["id"])
    assert listed["next"] == dict(kind="task",label="Unblock: Waiting on permit",task_id=stuck["id"],owner=None,due_date=None,blocked=True)
    assert listed["tasks"] == dict(total=3,done=1,blocked=1,unassigned=1,earliest_due="2026-12-01")
    assert "scope" not in listed["project"] and listed["project"]["board_id"] == bid
    client.patch(f"/api/items/{stuck['id']}",json={"status":"done"})
    detail=client.get(f"/api/jobs/{j['id']}").json()
    assert detail["next"]["label"] == "Later task" and detail["next"]["owner"] == "Demo field worker"
    assert detail["next_action"] == "Later task · Demo field worker · Due 2026-12-01"
    assert detail["project"]["scope"] == "Synthetic kitchen scope"
    assert client.get(f"/api/boards/{bid}").json()["job_id"] == j["id"]
    assert finished["status"] == "done" and client.get("/api/jobs/999999").status_code == 404

def test_price_history_reuses_saved_costs_for_administrators_only(client):
    _,first=saved(client)
    j2=fixture_job(client)
    e2=client.post(f"/api/jobs/{j2['id']}/estimates").json()
    newer=pricing();newer["sections"][0]["lines"][1]["unit_cost"]="4.10"
    client.put(f"/api/estimates/{e2['id']}",json=newer)
    history=client.get("/api/price-history").json()
    tile=next(h for h in history if h["description"]=="Tile")
    assert tile["unit_cost"] == "4.10" and tile["kind"] == "material" and tile["unit"] == "sq ft" and tile["jobs"] == 2
    assert not any(h["description"]=="Describe work" for h in history)
    # The estimate being edited is not its own history.
    assert next(h for h in client.get(f"/api/price-history?exclude={e2['id']}").json() if h["description"]=="Tile")["unit_cost"] == "3.25"
    login(client,"worker.demo")
    assert client.get("/api/price-history").status_code == 403

def test_field_update_returns_only_field_data_and_logs_activity(client):
    j,e=approved(client)
    bid=client.post(f"/api/estimates/{e['id']}/convert").json()["board_id"]
    group=client.get(f"/api/boards/{bid}").json()["groups"][0]["id"]
    worker=next(w for w in client.get("/api/workers").json() if w["name"]=="Demo field worker")
    client.put(f"/api/boards/{bid}/assignments",json={"user_ids":[worker["id"]]})
    task=client.post(f"/api/groups/{group}/items",json={"name":"Measure site","owner":worker["name"],"cost":750}).json()
    client.post(f"/api/groups/{group}/items",json={"name":"Order tile","owner":"Demo administrator","cost":900})
    login(client,"worker.demo")
    mine={t["name"]:t["mine"] for t in client.get(f"/api/work/{bid}").json()["tasks"]}
    assert mine == {"Measure site":True,"Order tile":False}
    r=client.patch(f"/api/work/{bid}/tasks/{task['id']}",json={"status":"blocked","notes":"Gate is locked"})
    assert r.status_code == 200
    body=r.json()
    assert body["status"] == "blocked" and body["notes"] == "Gate is locked" and body["mine"] is True
    assert set(body) == {"id","name","status","owner","due_date","notes","updated_at","section","mine","ok"}
    client.patch(f"/api/work/{bid}/tasks/{task['id']}",json={"status":"blocked","notes":"Gate is still locked"})
    login(client)
    messages=[a["message"] for a in client.get(f"/api/boards/{bid}").json()["activity"]]
    assert "Demo field worker moved Measure site to Blocked" in messages
    assert "Demo field worker added a note on Measure site" in messages
    client.patch(f"/api/items/{task['id']}",json={"owner":"Demo administrator","due_date":"2026-11-20"})
    messages=[a["message"] for a in client.get(f"/api/boards/{bid}").json()["activity"]]
    assert "Measure site assigned to Demo administrator" in messages and "Measure site due Nov 20" in messages
    assert client.patch(f"/api/items/{task['id']}",json={"name":""}).status_code == 422

def test_saved_date_is_frozen_with_the_approved_revision(client):
    j,e=saved(client)
    stamp=e["document"]["saved_at"]
    preview=client.get(f"/api/estimates/{e['id']}/preview").json()
    assert preview["prepared_at"] == stamp and preview["job_id"] == j["id"]
    done=client.post(f"/api/estimates/{e['id']}/approve",json={"version":e["version"],"approved_by":"C","note":"Demo"}).json()
    assert done["document"]["saved_at"] == stamp
    assert client.get(f"/api/estimates/{e['id']}/preview").json()["prepared_at"] == stamp


def test_skip_login_requires_demo_mode_and_preserves_worker_role(client, monkeypatch):
    client.cookies.clear()
    assert client.get('/api/auth/me').status_code == 401
    monkeypatch.setenv('DEMO_SKIP_LOGIN', '1')
    assert client.get('/api/auth/me').json()['demo_access'] is True
    assert client.get('/api/jobs').status_code == 200
    login(client, 'worker.demo')
    assert client.get('/api/auth/me').json()['role'] == 'worker'
    assert client.get('/api/jobs').status_code == 403
    client.cookies.clear()
    monkeypatch.setenv('DEMO_MODE', '0')
    assert client.get('/api/auth/me').status_code == 401
    assert client.get('/api/jobs').status_code == 401


def test_evidence_is_sourced_filterable_and_admin_only(client):
    j, e = saved(client)
    assert client.get('/api/assistant/evidence').json()['results'] == []
    evidence = client.get('/api/assistant/evidence?q=tile&approved_only=false').json()
    assert evidence['generated'] is False and evidence['total_matches'] == 1
    source = evidence['results'][0]
    assert source['unit_cost'] == '3.25'
    assert source['estimate_id'] == e['id'] and source['job_id'] == j['id']
    assert source['estimate_version'] == e['version'] and source['state'] == 'draft'
    assert client.get('/api/assistant/evidence?q=unmatched&approved_only=false').json()['results'] == []
    client.post(f"/api/estimates/{e['id']}/approve", json={'version': e['version'], 'approved_by': 'Demo', 'note': 'Test'})
    assert client.get('/api/assistant/evidence?q=TILE').json()['results'][0]['state'] == 'approved'
    assert client.get('/api/assistant/evidence', params={'q': 'a' * 201}).status_code == 422
    login(client, 'worker.demo')
    for path in ['/api/assistant/evidence', '/api/integrations', '/api/integrations/events']:
        assert client.get(path).status_code == 403
    client.cookies.clear()
    assert client.get('/api/assistant/evidence').status_code == 401


def test_integration_events_are_durable_ordered_and_idempotent(client):
    j, e = approved(client)
    for _ in range(3):
        client.post(f"/api/estimates/{e['id']}/approve", json={'version': 2, 'approved_by': 'Demo', 'note': 'Retry'})
        client.post(f"/api/estimates/{e['id']}/convert")
    first = client.get('/api/integrations/events?limit=1').json()
    assert first['has_more'] is True
    assert first['items'][0]['event_type'] == 'estimate.approved'
    second = client.get('/api/integrations/events', params={'after': first['next_cursor']}).json()
    assert len(second['items']) == 1 and second['has_more'] is False
    assert second['items'][0]['event_type'] == 'project.created'
    assert second['items'][0]['payload']['job_id'] == j['id']
    from app.bootstrap import initialize
    initialize()
    assert len(client.get('/api/integrations/events').json()['items']) == 2
    status = client.get('/api/integrations').json()
    assert status['recorded_events'] == 2 and status['external_delivery_enabled'] is False
    assert all(item['status'] == 'not_connected' for item in status['connections'])
    assert client.get('/api/integrations/events?after=-1').status_code == 422


def test_business_change_rolls_back_when_event_recording_fails(client, monkeypatch):
    _, e = saved(client)
    from app import workflow
    def fail(*args):
        raise RuntimeError('Synthetic journal failure')
    monkeypatch.setattr(workflow, 'record_event', fail)
    with pytest.raises(RuntimeError):
        client.post(f"/api/estimates/{e['id']}/approve", json={'version': e['version'], 'approved_by': 'Demo', 'note': 'Test'})
    assert client.get(f"/api/estimates/{e['id']}").json()['state'] == 'draft'
    assert client.get('/api/integrations/events').json()['items'] == []


def test_upgrade_backup_is_restorable_and_not_repeated(client):
    from pathlib import Path
    from app.bootstrap import initialize
    j, e = saved(client)
    # Simulate an existing database waiting for migration 002.
    with closing(db.connect()) as conn, conn:
        conn.execute("DELETE FROM schema_migrations WHERE version='002_integration_events'")
        conn.execute("DROP TABLE integration_events")
    initialize()
    snapshots = list((Path(db.DB_PATH).parent / 'backups').glob('*.db'))
    assert len(snapshots) == 1
    with closing(sqlite3.connect(snapshots[0])) as snapshot:
        assert snapshot.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        assert snapshot.execute('SELECT name FROM jobs WHERE id=?', (j['id'],)).fetchone()[0] == j['name']
        assert json.loads(snapshot.execute('SELECT document FROM estimates WHERE id=?', (e['id'],)).fetchone()[0]) == e['document']
        assert snapshot.execute("SELECT COUNT(*) FROM schema_migrations WHERE version='002_integration_events'").fetchone()[0] == 0
    initialize()
    assert len(list((Path(db.DB_PATH).parent / 'backups').glob('*.db'))) == 1
    assert client.get('/api/integrations').status_code == 200


def test_field_preview_is_read_only_redacted_and_admin_only(client):
    _, e = approved(client)
    bid = client.post(f"/api/estimates/{e['id']}/convert").json()['board_id']
    group = client.get(f'/api/boards/{bid}').json()['groups'][0]['id']
    worker = client.get('/api/workers').json()[0]
    client.post(f'/api/groups/{group}/items', json={'name': 'Preview task', 'owner': worker['name'], 'cost': 780})
    empty = client.get(f'/api/boards/{bid}/field-preview').json()
    assert empty['worker_name'] is None and not empty['job']['tasks'][0]['mine']
    client.put(f'/api/boards/{bid}/assignments', json={'user_ids': [worker['id']]})
    preview = client.get(f'/api/boards/{bid}/field-preview').json()
    assert preview['read_only'] is True and preview['worker_name'] == worker['name']
    assert preview['job']['tasks'][0]['mine'] is True
    assert 'cost' not in json.dumps(preview) and 'contract' not in json.dumps(preview)
    assert client.get('/api/auth/me').json()['role'] == 'admin'
    assert client.get('/api/boards/999999/field-preview').status_code == 404
    login(client, 'worker.demo')
    assert client.get(f'/api/boards/{bid}/field-preview').status_code == 403


def test_walkthrough_intake_booking_and_retries(client, monkeypatch):
    from uuid import uuid4
    body = dict(request_key=str(uuid4()), name="Test Client", email="walk@example.test", phone="",
                address="100 Example St", scope="Remodel a sample kitchen.", project_type="Kitchen",
                timeline="Within 3 months", budget="Still deciding")
    url = "https://calendar.google.com/calendar/appointments/schedules/test-schedule"
    assert client.put("/api/walkthroughs/settings", json={"booking_url": "https://calendar.google.com/other"}).status_code == 422
    assert client.put("/api/walkthroughs/settings", json={"booking_url": url}).status_code == 200
    client.cookies.clear()
    assert client.get("/api/walkthroughs").status_code == 401
    for _ in range(2):
        result = client.post("/api/public/walkthrough", json=body)
        assert result.status_code == 201 and result.json()["booking_url"] == url
    login(client)
    rows = client.get("/api/walkthroughs").json()["requests"]
    assert len(rows) == 1
    job = client.get("/api/jobs/" + str(rows[0]["id"])).json()
    assert job["status"] == "lead" and "Within 3 months" in job["scope"] and "Still deciding" in job["scope"]
    assert job["customer"]["email"] == body["email"]
    monkeypatch.setenv("TALLEY_GOOGLE_AVAILABILITY_REQUIRED", "1")
    body["request_key"] = str(uuid4())
    assert client.post("/api/public/walkthrough", json=body).json()["booking_url"] == ""
    monkeypatch.delenv("TALLEY_GOOGLE_AVAILABILITY_REQUIRED")
    client.put("/api/walkthroughs/settings", json={"booking_url": ""})
    body["request_key"] = str(uuid4())
    assert client.post("/api/public/walkthrough", json=body).json()["booking_url"] == ""
    monkeypatch.setenv("DEMO_SKIP_LOGIN", "1")
    body["request_key"] = str(uuid4())
    assert client.post("/api/public/walkthrough", json=body).json()["demo"]
    assert client.get("/api/walkthroughs").json()["requests"][0]["contact"] == "Jordan Example"


def test_receipts_spend_photo_retry_and_assignment_boundaries(client, monkeypatch):
    from io import BytesIO
    from uuid import uuid4
    from PIL import Image
    image = BytesIO()
    Image.new("RGB", (64, 32), "white").save(image, "PNG")
    board = client.post("/api/boards", json={"name": "Example property"}).json()["id"]
    worker = next(w for w in client.get("/api/workers").json() if w["name"] == "Demo field worker")
    client.put(f"/api/boards/{board}/assignments", json={"user_ids": [worker["id"]]})
    path = f"/api/work/{board}/receipts"
    fields = dict(request_key=str(uuid4()), vendor="Test Supply", purchased_on="2026-11-26", amount_cents="1099")
    def upload(data):
        return client.post(path, data=fields, files={"photo": ("sample.png", data, "image/png")})
    login(client, "worker.demo")
    assert upload(b"bad image").status_code == 422
    row = upload(image.getvalue())
    assert row.status_code == 201, row.text
    image_url = f"{path}/{row.json()['id']}/photo"
    assert upload(image.getvalue()).json() == row.json()
    assert client.get(path).json()["total_cents"] == 1099
    login(client, "other.demo")
    assert client.get(path).status_code == 404 and client.get(image_url).status_code == 404
    assert upload(image.getvalue()).status_code == 404
    login(client)
    assert client.get(image_url).headers["content-type"] == "image/jpeg"
    assert client.get(path).json()["items"][0]["submitted_by"] == "Demo field worker"
    client.put(f"/api/boards/{board}/assignments", json={"user_ids": []})
    login(client, "worker.demo")
    assert client.get(image_url).status_code == 404
    client.cookies.clear()
    monkeypatch.setenv("DEMO_SKIP_LOGIN", "1")
    assert client.get(path).json()["count"] == 0
    assert client.get(image_url).status_code == 404
    for _ in range(2):
        assert client.post(path + "/sample", json={"request_key": str(uuid4())}).status_code == 201
    assert client.get(path).json()["total_cents"] == 4872
    # Public demo visitors may now upload a real photo; it stays a demo row, out of signed-in spend.
    fields["request_key"] = str(uuid4())
    assert upload(image.getvalue()).status_code == 201
    assert client.get(path).json()["total_cents"] == 4872 + 1099


def test_shared_calendar_office_and_website(client):
    from uuid import uuid4
    from datetime import datetime, timedelta, timezone
    start = (datetime.now(timezone.utc) + timedelta(days=4)).replace(hour=17, minute=0, second=0, microsecond=0)
    slot = {"request_key": str(uuid4()), "title": "Test meeting", "starts_at": start.isoformat(), "duration_minutes": 30}
    row = client.post("/api/calendar", json=slot)
    assert row.status_code == 201, row.text
    assert client.post("/api/calendar", json=slot).json() == row.json()
    conflict = {**slot, "request_key": str(uuid4())}
    assert client.post("/api/calendar", json=conflict).status_code == 409
    body = dict(request_key=str(uuid4()), name="Example client", email="visit@example.test",
                address="10 Example St", scope="Walk the proposed addition.", project_type="Addition",
                timeline="Planning ahead", budget="Still deciding", visit_start=start.isoformat())
    client.cookies.clear()
    assert client.get("/api/calendar/upcoming").status_code == 401
    assert client.post("/api/public/walkthrough", json=body).status_code == 409
    body["visit_start"] = (start + timedelta(minutes=30)).isoformat()
    for _ in range(2):
        assert client.post("/api/public/walkthrough", json=body).status_code == 201
    login(client)
    result = client.get("/api/calendar", params={"start": start.date(), "end": (start+timedelta(days=1)).date()}).json()
    assert [r["status"] for r in result] == ["scheduled", "requested"]
    assert len(client.get("/api/walkthroughs").json()["requests"]) == 1
    visit = result[1]
    assert visit["job_id"] and visit["location"] == body["address"]
    assert client.patch(f"/api/calendar/{visit['id']}", json={"status": "scheduled"}).status_code == 200
    client.patch(f"/api/calendar/{row.json()['id']}", json={"status": "cancelled"})
    assert [m["id"] for m in client.get("/api/calendar/upcoming").json()] == [visit["id"]]
    login(client, "worker.demo")
    assert client.get("/api/calendar/upcoming").status_code == 403
    assert client.post("/api/calendar", json=slot).status_code == 403


def test_talley_new_estimate_uses_approved_markup_without_tax_changes(client):
    job = fixture_job(client)
    draft = client.post(f"/api/jobs/{job['id']}/estimates").json()
    assert draft["document"]["markup_percent"] == "22.5"
    assert draft["document"]["tax_basis"] == "none"
    p = pricing()
    p.update(markup_percent=draft["document"]["markup_percent"], tax_basis="none")
    p["sections"][0]["lines"] = [dict(description="Direct cost", kind="labor", quantity="1",
                                        unit="job", unit_cost="1000")]
    saved = client.put(f"/api/estimates/{draft['id']}", json=p)
    assert saved.status_code == 200, saved.text
    totals = saved.json()["document"]["totals"]
    assert (totals["cost_cents"], totals["markup_cents"], totals["total_cents"]) == (100000, 22500, 122500)


def test_receipt_adjustment_keeps_source_and_audits_retry(client, monkeypatch):
    from io import BytesIO
    from uuid import uuid4
    from PIL import Image
    image = BytesIO()
    Image.new("RGB", (32, 32), "white").save(image, "PNG")
    board = client.post("/api/boards", json={"name": "Clean synthetic job"}).json()["id"]
    worker = next(w for w in client.get("/api/workers").json() if w["name"] == "Demo field worker")
    client.put(f"/api/boards/{board}/assignments", json={"user_ids": [worker["id"]]})
    path = f"/api/work/{board}/receipts"
    login(client, "worker.demo")
    source = client.post(path, data=dict(request_key=str(uuid4()), vendor="Synthetic Supplier",
        purchased_on="2026-11-26", amount_cents="10000"), files={"photo": ("sample.png", image.getvalue(), "image/png")})
    assert source.status_code == 201, source.text
    href = f"{path}/{source.json()['id']}"
    adjustment = dict(request_key=str(uuid4()), expected_cents=10000, amount_cents=7500, reason="Partial return")
    assert client.post(href + "/adjustments", json=adjustment).status_code == 403
    login(client)
    before = client.get(href + "/photo").content
    first = client.post(href + "/adjustments", json=adjustment)
    assert first.status_code == 200, first.text
    assert client.post(href + "/adjustments", json=adjustment).json() == first.json()
    assert client.post(href + "/adjustments", json={**adjustment, "request_key":str(uuid4())}).status_code == 409
    result = client.get(path).json()
    assert result["count"] == 1 and result["total_cents"] == 7500
    assert result["items"][0]["original_cents"] == 10000
    assert client.get(href + "/photo").content == before
    assert client.get(href + "/adjustments").json()[0]["reason"] == "Partial return"
    assert client.post(href + "/adjustments", json={**adjustment, "request_key":str(uuid4()),
        "expected_cents":7500, "amount_cents":0, "reason":"Full return"}).status_code == 200
    assert client.get(path).json()["total_cents"] == 0
    client.cookies.clear()
    monkeypatch.setenv("DEMO_SKIP_LOGIN", "1")
    assert client.post(href + "/adjustments", json=adjustment).status_code == 403
    assert client.post(path + "/sample", json={"request_key":str(uuid4())}).status_code == 201
    assert client.get(path).json()["total_cents"] == 4872
    login(client)
    assert client.get(path).json()["total_cents"] == 0


def test_google_check_requires_office_and_rechecks_before_approval(client, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4
    from app import calendar
    start = datetime.now(timezone.utc) + timedelta(days=2)
    response = client.post("/api/public/walkthrough", json=dict(request_key=str(uuid4()),
        name="Sample", email="sample@example.test", address="10 Example St", scope="Walk the yard.",
        project_type="Other", timeline="Planning ahead", budget="Still deciding", visit_start=start.isoformat()))
    assert response.status_code == 201, response.text
    row = client.get("/api/calendar/upcoming").json()[0]
    url = f"/api/calendar/{row['id']}"
    assert client.get(url + "/availability").json() == {"status": "not_connected"}
    monkeypatch.setattr(calendar, "google_availability", lambda start, duration, demo: "busy")
    assert client.get(url + "/availability").json() == {"status": "busy"}
    assert client.patch(url, json={"status":"scheduled"}).status_code == 409
    monkeypatch.setattr(calendar, "google_availability", lambda start, duration, demo: "unavailable")
    assert client.patch(url, json={"status":"scheduled"}).status_code == 503
    assert client.get("/api/calendar/upcoming").json()[0]["status"] == "requested"
    monkeypatch.setattr(calendar, "google_availability", lambda start, duration, demo: "open")
    assert client.patch(url, json={"status":"scheduled"}).json()["status"] == "scheduled"
    login(client, "worker.demo")
    assert client.get(url + "/availability").status_code == 403


def test_google_adapter_from_mock_provider_only_returns_busy_status(monkeypatch):
    from app import google_availability as module
    import httpx
    raw_client = httpx.Client
    for suffix, val in {"AVAILABILITY_REQUIRED":"1", "CALENDAR_ID":"test@example.test",
                        "CLIENT_ID":"mock", "CLIENT_SECRET":"mock", "REFRESH_TOKEN":"mock"}.items():
        monkeypatch.setenv("TALLEY_GOOGLE_" + suffix, val)

    def mock(req):
        if str(req.url) == module.TOKEN_URL:
            return httpx.Response(200, json={"access_token":"mock-access"})
        assert str(req.url) == module.FREEBUSY_URL and req.headers["Authorization"] == "Bearer mock-access"
        body = json.loads(req.content)
        assert body["items"] == [{"id":"test@example.test"}]
        return httpx.Response(200, json={"calendars":{"test@example.test":{"busy":[{"start":body["timeMin"],
                                                                           "end":body["timeMax"]}]}}})

    monkeypatch.setattr(module.httpx, "Client", lambda **kw: raw_client(transport=httpx.MockTransport(mock), **kw))
    assert module.google_availability(1800000000, 30) == "busy"
    assert module.google_availability(1800000000, 30, demo=True) == "not_connected"
    monkeypatch.delenv("TALLEY_GOOGLE_REFRESH_TOKEN")
    assert module.google_availability(1800000000, 30) == "unavailable"


def test_phase1_acceptance_lead_to_worker_photo_update(client, monkeypatch):
    """Agreement 6.3: admin creates a lead, links it to a job, assigns a worker and updates
    status; the worker opens only assigned work and submits a photo with a description;
    the admin sees that update under the correct job."""
    from io import BytesIO
    from uuid import uuid4
    from PIL import Image
    image = BytesIO()
    Image.new("RGB", (64, 32), "gray").save(image, "PNG")
    j, e = approved(client)
    assert client.get(f"/api/jobs/{j['id']}").json()["status"] != "complete"
    board = client.post(f"/api/estimates/{e['id']}/convert").json()["board_id"]
    other_board = client.post("/api/boards", json={"name": "Unassigned property"}).json()["id"]
    worker = next(w for w in client.get("/api/workers").json() if w["name"] == "Demo field worker")
    assert client.put(f"/api/boards/{board}/assignments", json={"user_ids": [worker["id"]]}).status_code == 200
    assert client.patch(f"/api/jobs/{j['id']}/status", json={"status": "active"}).status_code == 200
    path = f"/api/work/{board}/updates"
    fields = dict(request_key=str(uuid4()), description="Cabinets hung on the north wall")

    def upload(p=path, data=None, f=fields):
        return client.post(p, data=f, files={"photo": ("site.png", data or image.getvalue(), "image/png")})

    login(client, "worker.demo")
    assert [w["id"] for w in client.get("/api/work").json()] == [board]
    assert upload(f"/api/work/{other_board}/updates").status_code == 404
    assert upload(data=b"not an image").status_code == 422
    assert upload(f={**fields, "description": "   "}).status_code == 422
    row = upload()
    assert row.status_code == 201, row.text
    assert upload().json() == row.json()  # retry is idempotent
    mine = client.get(path).json()
    assert mine["count"] == 1 and mine["items"][0]["description"] == fields["description"]
    assert mine["items"][0]["created_at"]
    login(client, "other.demo")
    assert client.get(path).status_code == 404
    assert client.get(f"{path}/{row.json()['id']}/photo").status_code == 404
    login(client)
    office = client.get(path).json()
    assert office["items"][0]["submitted_by"] == "Demo field worker"
    assert client.get(f"{path}/{row.json()['id']}/photo").headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/work/{other_board}/updates").json()["count"] == 0
    activity = client.get(f"/api/boards/{board}").json()["activity"]
    assert any("photo update" in a["message"] for a in activity)
    client.cookies.clear()
    monkeypatch.setenv("DEMO_SKIP_LOGIN", "1")
    assert upload().status_code == 403


def test_restoration_exact_line_pricing_and_revision(client):
    j = fixture_job(client)
    e = client.post(f"/api/jobs/{j['id']}/estimates").json()
    p = dict(version=1, estimate_format="restoration", markup_percent="0", tax_percent="0", tax_basis="none",
             sections=[dict(name="Synthetic room",lines=[
                dict(description="Test remove and replace",kind="material",quantity="12.5",unit="SF",
                     unit_cost="7.00",quote_rate="8.40",remove_rate="1.60",line_tax="4.25",line_op="25.00"),
                dict(description="Test labor",kind="labor",quantity="2",unit="HR",
                     unit_cost="40",quote_rate="50",remove_rate="0",line_tax="0",line_op="20"),
             ])])
    response=client.put(f"/api/estimates/{e['id']}",json=p)
    assert response.status_code == 200, response.text
    d=response.json()["document"]
    assert d["totals"]["total_cents"] == 27425
    assert d["totals"]["cost_cents"] == 16750
    preview=client.get(f"/api/estimates/{e['id']}/preview").json()["document"]
    assert preview["estimate_format"]=="restoration"
    line=preview["sections"][0]["lines"][0]
    assert line["remove_rate"]=="1.60" and line["replace_rate"]=="8.40"
    assert line["total_cents"]==15425 and line["op_cents"]==2500 and line["tax_cents"]==425
    assert preview["sections"][0]["total_cents"]==27425
    assert "Test remove and replace" not in client.get("/api/price-history").text
    assert "Test remove and replace" not in client.get("/api/assistant/evidence?approved_only=false").text
    assert client.put(f"/api/estimates/{e['id']}", json=pricing(2)).status_code==409
    p["version"]=2; p["markup_percent"]="20"
    assert client.put(f"/api/estimates/{e['id']}",json=p).status_code==422
    p["markup_percent"]="0"; p["estimate_format"]="standard"
    assert client.put(f"/api/estimates/{e['id']}",json=p).status_code==422
    assert client.get(f"/api/estimates/{e['id']}").json()["document"]==d
    assert client.post(f"/api/estimates/{e['id']}/approve",json={"version":2,"approved_by":"Test","note":"Synthetic"}).status_code==200
    rev=client.post(f"/api/jobs/{j['id']}/estimates").json()
    assert rev["document"]["estimate_format"]=="restoration"
    assert rev["document"]["totals"]==d["totals"]


@pytest.mark.parametrize("fmt",["standard","trade"])
def test_new_proposal_format(client,fmt):
    j=fixture_job(client)
    e=client.post(f"/api/jobs/{j['id']}/estimates").json()
    p=pricing(); p["estimate_format"]=fmt
    if fmt=="standard":
        p["markup_percent"]="0"
        for line,rate in zip(p["sections"][0]["lines"],["78","3.90","300"]):
            line["quote_rate"]=rate
    response=client.put(f"/api/estimates/{e['id']}",json=p)
    assert response.status_code==200, response.text
    view=client.get(f"/api/estimates/{e['id']}/preview").json()["document"]
    assert view["totals"]["total_cents"]==133740
    line=view["sections"][0]["lines"][0]
    if fmt=="standard":
        assert line["selling_rate_cents"]==7800
        assert "direct_cents" not in line and "op_cents" not in view["totals"]
    else:
        assert view["totals"]["direct_cents"]==109500
        assert view["totals"]["op_cents"]==21900
        assert view["sections"][0]["direct_cents"]==109500
    assert "unit_cost" not in line

def test_quote_rate_is_not_remarked_or_mistaken_for_internal_cost():
    p=pricing();p.update(estimate_format="standard",markup_percent="0",tax_percent="0",tax_basis="none")
    p["sections"]=[dict(name="Trade",lines=[dict(description="Synthetic quote",kind="material",quantity="1",unit="EA",unit_cost="75",quote_rate="100")])]
    totals=calculate(EstimateIn(**p))["totals"]
    assert totals["total_cents"]==10000 and totals["cost_cents"]==7500 and totals["markup_cents"]==2500
    p["markup_percent"]="22.5"
    from pydantic import ValidationError
    with pytest.raises(ValidationError): EstimateIn(**p)
