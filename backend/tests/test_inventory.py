from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from uuid import uuid4

from app.material_forecast import forecast
from test_workflow import client, login, fixture_job

ROOT = "/api/inventory"


def material(client, sku="PLY-34", **extra):
    payload = {"sku":sku, "name":"Synthetic 3/4 plywood", "unit":"sheet", "storage":"Shop rack A", "reorder_point":"5", **extra}
    response = client.post(ROOT + "/items", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def move(client, item, kind, qty, job=None, **extra):
    return client.post(f"{ROOT}/items/{item}/movements", json=dict(
        kind=kind, quantity=qty, job_id=job, request_key=str(uuid4()), note="Synthetic test", **extra))


def test_stock_flow_returns_retry_and_archive(client):
    item = material(client)
    job = fixture_job(client)["id"]
    assert client.post(ROOT + "/items", json={"sku":"ply-34","name":"Duplicate","unit":"sheet"}).status_code == 409
    assert move(client,item,"receive","10.125").json()["balance_milli"] == 10125
    assert move(client,item,"issue","4.125",job).json()["balance_milli"] == 6000
    assert move(client,item,"return","4.126",job).status_code == 409
    assert move(client,item,"return","1",job).json()["balance_milli"] == 7000
    assert move(client,item,"count","5",expected_on_hand_milli=6000).status_code == 409
    assert move(client,item,"count","5",expected_on_hand_milli=7000).json()["balance_milli"] == 5000
    assert move(client,item,"issue","6",job).status_code == 409
    assert move(client,item,"receive","0.0001").status_code == 422
    edit = {"name":"Updated name","storage":"Rack B","reorder_point":"5","archived":True}
    assert client.patch(f"{ROOT}/items/{item}",json=edit).status_code == 409
    assert move(client,item,"count","0",expected_on_hand_milli=5000).status_code == 201
    assert client.patch(f"{ROOT}/items/{item}",json=edit).status_code == 200
    assert move(client,item,"receive","1").status_code == 409
    assert client.patch(f"{ROOT}/items/{item}",json={**edit,"archived":False}).status_code == 200
    result = client.get(ROOT).json()
    assert result["summary"] == {"active":1,"low":1,"out":1,"quoted":0}
    assert result["items"][0]["days_cover"] is None
    trail = client.get(f"{ROOT}/items/{item}/movements").json()
    assert len(trail["rows"]) == 5
    assert trail["rows"][2]["job_id"] == job


def test_concurrent_uses_and_duplicate_retries(client):
    item = material(client)
    job = fixture_job(client)["id"]
    assert move(client,item,"receive","10").status_code == 201
    fields = dict(kind="issue",quantity="7",job_id=job,note="Same phone retry",request_key=str(uuid4()))
    path = f"{ROOT}/items/{item}/movements"
    with ThreadPoolExecutor(max_workers=4) as pool:
        hits = list(pool.map(lambda _: client.post(path,json=fields),range(6)))
    assert all(r.status_code == 201 and r.json() == hits[0].json() for r in hits)
    assert client.post(path,json={**fields,"quantity":"2"}).status_code == 409
    assert client.post(path,json={**fields,"request_key":str(uuid4())}).status_code == 409
    assert client.get(ROOT).json()["items"][0]["on_hand_milli"] == 3000


def test_inventory_permissions_and_supplier_forecast(client,monkeypatch):
    item = material(client)
    today = date.today()
    link = f"{ROOT}/items/{item}"
    assert client.get(link+"/forecast").json()["projection"]["status"] == "insufficient"
    for n in range(8):
        d = today-timedelta(days=7*(8-n))
        q = dict(supplier="Sample Supply", observed_on=d.isoformat(), unit_cost=str(20+n), reference=f"TEST-{n}")
        assert client.post(link+"/quotes",json=q).status_code == 201
        assert client.post(link+"/quotes",json=q).status_code == 201
    response = client.post(link+"/quotes",json={**q,"supplier":" sample   supply ","unit_cost":"999"})
    assert response.status_code == 409
    assert client.post(link+"/quotes",json={**q,"supplier":"Other shop","unit_cost":"999"}).status_code == 201
    assert client.post(link+"/quotes",json={**q,"observed_on":(today+timedelta(days=2)).isoformat()}).status_code == 422
    data = client.get(link+"/forecast",params={"supplier":"sample supply","horizon":14}).json()
    assert data["projection"]["status"] == "available" and data["projection"]["last_cents"] == 2700
    assert len(data["series"]) == 8 and len(data["suppliers"]) == 2
    assert client.get(link+"/forecast",params={"supplier":"missing"}).status_code == 404
    login(client,"worker.demo")
    assert client.get(ROOT).status_code == 403
    assert client.get(link+"/movements").status_code == 403
    assert client.post(link+"/quotes",json=q).status_code == 403
    client.cookies.clear()
    assert client.get(ROOT).status_code == 401
    monkeypatch.setenv("DEMO_SKIP_LOGIN","1")
    assert client.get(ROOT).status_code == 403
    assert client.get(link+"/forecast").status_code == 403


def test_forecast_uses_backtested_trend_only_with_supported_horizon():
    today=date(2026,12,12)
    rows=[{"observed_on":(today-timedelta(days=(9-n)*7)).isoformat(),"unit_cents":2000+100*n} for n in range(10)]
    result=forecast(rows,today,14)
    assert result["estimate_cents"]==3100 and result["model"]=="trend" and result["mae_cents"]==0
    assert forecast(rows,today,60)["model"]=="last_quote"
    assert forecast(rows,today+timedelta(days=46),14)["status"]=="stale"
    assert forecast(rows[:5],today,14)["status"]=="insufficient"


def test_supplier_pack_prices_are_normalized(client):
    from app.inventory import ZONE
    item = material(client)
    root = f"{ROOT}/items/{item}"
    day = datetime.now(ZONE).date()
    q = {"supplier":"Sample Supply", "reference":"Pack quote", "observed_on":day.isoformat(),
         "quote_total":"48.00", "quote_quantity":"4"}
    assert client.post(root+"/quotes",json=q).status_code == 201
    assert client.post(root+"/quotes",json=q).status_code == 201
    assert client.post(root+"/quotes",json={**q,"quote_quantity":"0"}).status_code == 422
    rows = client.get(root+"/forecast").json()["series"]
    assert rows == [{"observed_on":day.isoformat(),"unit_cents":1200,
                     "reference":"Pack quote · USD 48.00 for 4 × sheet"}]
