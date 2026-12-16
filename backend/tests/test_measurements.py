from pathlib import Path

import pytest

from app import measurements as m
from test_workflow import client, login  # noqa: F401

FIX = Path(__file__).parent / "fixtures"


def test_lengths_and_squares():
    assert m.feet("61' 1/4\"") == pytest.approx(61 + 0.25 / 12, abs=1e-4)
    assert m.feet("80' 3 1/4\"") == pytest.approx(80 + 3.25 / 12, abs=1e-4)
    assert m.feet("16'") == 16 and m.feet('7"') == pytest.approx(7 / 12, abs=1e-4) and m.feet("-") is None
    assert m.squares("6⅔") == pytest.approx(6.667, abs=1e-3) and m.squares("2¾") == 2.75 and m.squares("7") == 7


def test_magicplan_rooms_floors_walls_and_notes():
    d = m.parse((FIX / "magicplan_sample.txt").read_text())
    assert d["source"] == "magicplan" and d["total_sqft"] == 612.5 and d["room_count"] == 3
    assert [(r["name"], r["floor"]) for r in d["rooms"]] == [
        ("Kitchen", "1st Floor"), ("Living Room", "1st Floor"), ("Finished Basement", "Basement • Level 1")]
    kitchen, living, basement = d["rooms"]
    assert kitchen["wall_sqft"] == 456.0 and kitchen["width_ft"] == 12.5  # 57 ft around x 8 ft tall
    assert living["ceiling_ft"] == 8.5 and living["perimeter_ft"] == pytest.approx(60.0208, abs=1e-3)
    assert basement["ceiling_ft"] is None and basement["wall_sqft"] is None  # no height in the scan: don't guess
    assert d["floors"] == [{"name": "1st Floor", "sqft": 400.0}, {"name": "Basement • Level 1", "sqft": 212.5}]
    assert d["notes"] == [{"where": "Whole project", "text": "Leak at rear wall, check subfloor"},  # footer line left out
                          {"where": "Basement • Level 1", "text": "Water stains on ceiling, soffit damaged"}]


def test_hover_roof_siding_and_openings():
    d = m.parse((FIX / "hover_sample.txt").read_text())
    assert d["source"] == "hover" and d["roof_sqft"] == 1200 and d["roof_facets"] == 4 and d["pitch"] == "6/12"
    assert d["roof_waste"][2] == {"waste_pct": 10, "sqft": 1320, "squares": pytest.approx(13.333, abs=1e-3)}
    assert d["eaves_ft"] == pytest.approx(70 + 0.5 / 12, abs=1e-4) and d["rakes_ft"] == pytest.approx(40.25)
    assert d["ridges_hips_ft"] == 30 and d["valleys_ft"] is None and d["drip_edge_ft"] == 140.5
    assert d["siding_waste"][1] == {"waste_pct": 10, "sqft": 550, "squares": 5.5}
    assert d["siding_with_openings_waste"][2]["squares"] == pytest.approx(7.333, abs=1e-3)
    assert (d["brick_sqft"], d["stucco_sqft"], d["windows"], d["doors"], d["footprint_sqft"]) == (100, 50, 2, 1, 900)


def test_other_files_are_refused_plainly():
    with pytest.raises(ValueError, match="doesn't look like a Magicplan or HOVER report"):
        m.parse("Invoice #4471\nTotal due $1,200")


def _pdf(text):
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    from io import BytesIO
    out = BytesIO()
    c = canvas.Canvas(out, pagesize=letter)
    y = 760
    for line in text.splitlines():
        if y < 40:
            c.showPage()
            y = 760
        c.setFont("DejaVu", 9)
        c.drawString(30, y, line)
        y -= 12
    c.save()
    return out.getvalue()


def _register_font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    import glob
    paths = glob.glob("/usr/share/fonts/**/DejaVuSans.ttf", recursive=True)
    if paths and "DejaVu" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("DejaVu", paths[0]))
    return bool(paths)


def test_upload_pdf_view_and_remove(client, monkeypatch):
    pytest.importorskip("reportlab")
    if not _register_font():
        pytest.skip("no unicode font to draw the sample PDF")
    c = client.post("/api/customers", json={"name": "Measure Test", "contact": "Test", "email": "m@example.test", "phone": "215-555-0101"}).json()
    job = client.post("/api/jobs", json={"customer_id": c["id"], "name": "Rear wall repair", "address": "1 Example St", "scope": "Synthetic"}).json()
    path = f"/api/jobs/{job['id']}/measurements"
    pdf = _pdf((FIX / "magicplan_sample.txt").read_text())
    r = client.post(path, files={"report": ("Sample Report.pdf", pdf, "application/pdf")})
    assert r.status_code == 201, r.text
    assert r.json()["data"]["total_sqft"] == 612.5 and len(r.json()["data"]["rooms"]) == 3
    bad = client.post(path, files={"report": ("notes.pdf", b"not a pdf", "application/pdf")})
    assert bad.status_code == 422
    items = client.get(path).json()["items"]
    assert [i["source"] for i in items] == ["magicplan"] and "Sample Client" not in str(items)  # no customer name kept
    login(client, "worker.demo")
    assert client.get(path).status_code == 403  # field crew don't see office measurements
    login(client)
    assert client.delete(f"{path}/{items[0]['id']}").status_code == 200 and client.get(path).json()["items"] == []
    client.cookies.clear()
    monkeypatch.setenv("DEMO_SKIP_LOGIN", "1")
    assert client.post(path, files={"report": ("x.pdf", pdf, "application/pdf")}).status_code == 403
