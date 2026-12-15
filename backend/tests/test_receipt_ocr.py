from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest

from app import receipt_ocr
from test_workflow import client, login  # noqa: F401  (fixture)

TODAY = date(2026, 12, 15)


def test_parse_big_box_receipt():
    text = "LOWE'S HOME CENTERS, LLC\n2106 S Christopher Columbus Blvd\nSALE\nLUMBER 2X6X10   4 @ 8.47  33.88\n" \
           "SUBTOTAL: 33.88\nTAX: 2.03\nINVOICE TOTAL: 35.91\nVISA: 35.91\nDec 10, 2026 9:14AM\nTOTAL SAVINGS 4.00"
    assert receipt_ocr.parse(text, TODAY) == {"vendor": "Lowe's", "amount_cents": 3591, "purchased_on": "2026-12-10"}


def test_parse_small_supplier_amount_on_next_line_and_iso_date():
    text = "KENSINGTON LUMBER & SUPPLY\n2026-12-01\nPine 1x4   12.00\nSubtotal 1,212.00\nTax 72.72\nBALANCE DUE\n$1,284.72\nChange 0.00"
    assert receipt_ocr.parse(text, TODAY) == {"vendor": "Kensington Lumber & Supply", "amount_cents": 128472,
                                              "purchased_on": "2026-12-01"}


def test_parse_ignores_future_and_ancient_dates_and_handles_no_total_label():
    text = "Corner Hardware\n01/02/2031\n06/30/2019\nNails 4.99\nGlue 7.25"
    assert receipt_ocr.parse(text, TODAY) == {"vendor": "Corner Hardware", "amount_cents": 725, "purchased_on": None}


@pytest.mark.skipif(not receipt_ocr.available(), reason="tesseract not installed")
def test_scan_reads_a_phone_photo_and_saves_nothing(client):
    board = client.post("/api/boards", json={"name": "Scan project"}).json()["id"]
    photo = (Path(__file__).parent / "fixture_receipt.jpg").read_bytes()
    r = client.post(f"/api/work/{board}/receipts/scan", files={"photo": ("r.jpg", photo, "image/jpeg")})
    assert r.status_code == 200, r.text
    assert r.json()["vendor"] == "Home Depot" and r.json()["amount_cents"] == 5441
    assert r.json()["purchased_on"] == "2026-12-14"
    assert client.get(f"/api/work/{board}/receipts").json()["count"] == 0
    login(client, "other.demo")
    assert client.post(f"/api/work/{board}/receipts/scan", files={"photo": ("r.jpg", photo, "image/jpeg")}).status_code == 404


def test_public_demo_can_upload_a_real_photo_kept_out_of_real_spend(client, monkeypatch):
    board = client.post("/api/boards", json={"name": "Demo camera project"}).json()["id"]
    photo = (Path(__file__).parent / "fixture_receipt.jpg").read_bytes()
    client.cookies.clear()
    monkeypatch.setenv("DEMO_SKIP_LOGIN", "1")
    path = f"/api/work/{board}/receipts"
    for vendor in ("Home Depot", "Lowe's"):
        fields = dict(request_key=str(uuid4()), vendor=vendor, purchased_on="2026-12-14", amount_cents="5441")
        assert client.post(path, data=fields, files={"photo": ("r.jpg", photo, "image/jpeg")}).status_code == 201
    ledger = client.get(path).json()
    assert ledger["count"] == 2 and ledger["total_cents"] == 10882
    assert client.get(f"{path}/{ledger['items'][0]['id']}/photo").headers["content-type"] == "image/jpeg"
    monkeypatch.delenv("DEMO_SKIP_LOGIN")
    login(client)
    assert client.get(path).json()["total_cents"] == 0  # signed-in office spend excludes demo uploads
