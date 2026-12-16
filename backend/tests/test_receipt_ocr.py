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


def test_public_demo_blocks_real_receipt_upload_and_ocr_but_accepts_single_sample(client, monkeypatch):
    board = client.post("/api/boards", json={"name": "Demo camera project"}).json()["id"]
    client.cookies.clear()
    monkeypatch.setenv("DEMO_SKIP_LOGIN", "1")
    path = f"/api/work/{board}/receipts"
    fields = dict(request_key=str(uuid4()), vendor="Example Supply", purchased_on="2026-12-14", amount_cents="5441")
    photo = {"photo": ("r.jpg", b"synthetic content", "image/jpeg")}
    assert client.post(path, data=fields, files=photo).status_code == 403
    assert client.post(path + "/scan", files=photo).status_code == 403
    assert client.get(path).json()["count"] == 0
    for _ in range(2):
        assert client.post(path + "/sample", json={"request_key": str(uuid4())}).status_code == 201
    ledger = client.get(path).json()
    assert ledger["count"] == 1 and ledger["total_cents"] == 4872
    assert client.get(f"{path}/{ledger['items'][0]['id']}/photo").headers["content-type"] == "image/jpeg"
    monkeypatch.delenv("DEMO_SKIP_LOGIN")
    login(client)
    assert client.get(path).json()["total_cents"] == 0


def test_ai_key_alone_does_not_send_receipt_outside_app(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "not-used")
    monkeypatch.delenv("TALLEY_RECEIPT_EXTERNAL_OCR", raising=False)
    monkeypatch.setattr(receipt_ocr, "available", lambda: False)
    def unexpected(*args, **kwargs):
        pytest.fail("receipt leaked to the external OCR route")
    monkeypatch.setattr(receipt_ocr, "read_with_ai", unexpected)
    assert receipt_ocr.suggest(b"synthetic file") is None
    assert not receipt_ocr.external_enabled()


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body

    def raise_for_status(self):
        pass


def test_ai_reader_uses_only_free_vision_models_and_falls_through_rate_limits(monkeypatch):
    receipt_ocr._vision.update(at=0.0, ids=[])
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("TALLEY_RECEIPT_EXTERNAL_OCR", "1")
    catalog = {"data": [
        {"id": "paid/vision", "architecture": {"input_modalities": ["text", "image"]}, "pricing": {"prompt": "0.000001", "completion": "0.000002"}},
        {"id": "free/text-only", "architecture": {"input_modalities": ["text"]}, "pricing": {"prompt": "0", "completion": "0"}},
        {"id": "google/gemma-3-27b-it:free", "architecture": {"input_modalities": ["text", "image"]}, "pricing": {"prompt": "0", "completion": "0"}},
        {"id": "qwen/qwen2.5-vl-72b-instruct:free", "architecture": {"input_modalities": ["image", "text"]}, "pricing": {"prompt": "0", "completion": "0"}},
    ]}
    calls = []
    monkeypatch.setattr(receipt_ocr.httpx, "get", lambda *a, **k: FakeResponse(200, catalog))

    def post(url, json, **k):
        calls.append(json["model"])
        if json["model"].startswith("qwen"):
            return FakeResponse(429, {"error": {"message": "rate limited"}})
        return FakeResponse(200, {"choices": [{"message": {"content":
            '```json\n{"vendor": "The Home Depot", "total": "$54.41", "date": "2026-12-14"}\n```'}}]})
    monkeypatch.setattr(receipt_ocr.httpx, "post", post)
    photo = (Path(__file__).parent / "fixture_receipt.jpg").read_bytes()
    result = receipt_ocr.suggest(photo)
    assert calls == ["qwen/qwen2.5-vl-72b-instruct:free", "google/gemma-3-27b-it:free"]
    assert result == {"vendor": "The Home Depot", "amount_cents": 5441, "purchased_on": "2026-12-14", "source": "ai"}


def test_ai_output_is_validated():
    assert receipt_ocr.from_json('{"vendor": null, "total": "abc", "date": "2031-01-01"}', TODAY) is None
    assert receipt_ocr.from_json('nothing useful', TODAY) is None
    assert receipt_ocr.from_json('{"vendor":"Ace","total":12.5,"date":null}', TODAY) == {
        "vendor": "Ace", "amount_cents": 1250, "purchased_on": None}
