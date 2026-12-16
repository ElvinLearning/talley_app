"""Import room and exterior measurements from Magicplan and HOVER PDF reports.

The office uploads the PDF the scanning app produced (Magicplan for interiors, HOVER for roofs
and siding). We read the text, pull out the measurements, and keep only the numbers and notes
with the job. The PDF itself, photos, the customer's name and address are not stored.
"""
import json
import re
from contextlib import closing
from datetime import datetime, timezone
from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .auth import admin
from .db import connect
from .workflow import require

router = APIRouter(prefix="/api/jobs/{job_id}/measurements")
MAX_PDF = 40 * 1024 * 1024
MAX_PAGES = 400

# ---- lengths ----------------------------------------------------------------------------------
FRAC = r"(?:\s*(\d+)/(\d+))?"
LEN = re.compile(r"(?:(\d+)')?\s*(?:(\d+)" + FRAC + r'"|(\d+)/(\d+)")?')


def feet(text):
    """Feet as a float from '61\\' 3 1/4"', '16\\'', '7"', '61\\' 1/4"'. None if unreadable."""
    s = (text or "").strip().replace("″", '"').replace("′", "'")
    m = re.fullmatch(r"(?:(\d+)')?\s*(?:(\d+)?\s*(?:(\d+)/(\d+))?\")?", s)
    if not s or not m or not any(m.groups()):
        return None
    ft, inch, num, den = m.groups()
    total = float(ft or 0) + float(inch or 0) / 12
    if num and den and float(den):
        total += float(num) / float(den) / 12
    return round(total, 4)


def num(text):
    try:
        return float(text.replace(",", ""))
    except (AttributeError, ValueError):
        return None


FRACTIONS = {"¼": .25, "⅓": 1 / 3, "½": .5, "⅔": 2 / 3, "¾": .75}


def squares(text):
    """'6⅔' -> 6.667, '7' -> 7.0"""
    m = re.fullmatch(r"(\d*)([¼⅓½⅔¾]?)", (text or "").strip())
    if not m or not (m.group(1) or m.group(2)):
        return None
    return round(float(m.group(1) or 0) + FRACTIONS.get(m.group(2), 0), 3)


# ---- Magicplan --------------------------------------------------------------------------------
SKIP_NOTES = re.compile(r"^(THIS FLOOR PLAN|INCLUDING, WITHOUT|CS3 |Page \d)", re.I)


def parse_magicplan(text):
    lines = [l.strip() for l in text.splitlines()]
    rooms, floors, notes = [], {}, []
    heading = "Whole project"
    for i, line in enumerate(lines):
        if line.startswith("▼ ") and not line.startswith("▼ Photos"):
            m = re.match(r"▼ (.+?) TOTAL AREA: ([\d.,]+) sq ft.*?ROOMS: (\d+)", line)
            if m:
                floors[m.group(1).strip()] = num(m.group(2))
                heading = m.group(1).strip()
            else:
                heading = line[2:].strip()
        if line.startswith("WIDTH:") and i + 1 < len(lines) and lines[i + 1].startswith("AREA:"):
            name_line = next((lines[j] for j in range(i - 1, max(i - 4, -1), -1) if lines[j].startswith("▼ ")), None)
            if not name_line:
                continue
            floor = lines[i - 1] if not lines[i - 1].startswith("▼ ") else ""
            w = re.search(r"WIDTH: (.+?)(?: •|$)", line)
            l = re.search(r"LENGTH: (.+?)(?: •|$)", line)
            c = re.search(r"CEILING HEIGHT: (.+?)$", line)
            a = re.search(r"AREA: ([\d.,]+) sq ft", lines[i + 1])
            p = re.search(r"PERIMETER: (.+)$", lines[i + 1])
            perimeter = feet(p.group(1)) if p else None
            ceiling = feet(c.group(1)) if c else None
            rooms.append({
                "name": name_line[2:].strip(), "floor": floor,
                "width_ft": feet(w.group(1)) if w else None, "length_ft": feet(l.group(1)) if l else None,
                "ceiling_ft": ceiling, "floor_sqft": num(a.group(1)) if a else None, "perimeter_ft": perimeter,
                "wall_sqft": round(perimeter * ceiling, 1) if perimeter and ceiling else None,
            })
        if line == "Notes" and i + 1 < len(lines):
            body = []
            for k, nxt in enumerate(lines[i + 1:i + 6]):
                # A note is its first line plus wrapped lines that continue mid-sentence (start lowercase).
                if not nxt or SKIP_NOTES.match(nxt) or nxt.startswith("▼") or nxt == "Photos":
                    break
                if k and not nxt[0].islower():
                    break
                body.append(nxt)
            if body:
                notes.append({"where": heading, "text": " ".join(body)[:500]})
    total = re.search(r"TOTAL AREA: ([\d.,]+) sq ft • LIVING AREA: [\d.,]+ sq ft • FLOORS: (\d+) • ROOMS: (\d+)", text)
    if not rooms:
        raise ValueError("No rooms were found in this Magicplan report.")
    seen, unique = set(), []
    for r in rooms:  # each room's page can be repeated; keep the first copy
        key = (r["name"], r["floor"], r["floor_sqft"], r["perimeter_ft"])
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return {
        "source": "magicplan",
        "total_sqft": num(total.group(1)) if total else round(sum(r["floor_sqft"] or 0 for r in unique), 2),
        "room_count": int(total.group(3)) if total else len(unique),
        "floors": [{"name": k, "sqft": v} for k, v in floors.items()],
        "rooms": unique,
        "wall_sqft": round(sum(r["wall_sqft"] or 0 for r in unique), 1),
        "notes": notes[:40],
    }


# ---- HOVER ------------------------------------------------------------------------------------
def _after(text, label, pattern):
    m = re.search(re.escape(label) + r"\s+" + pattern, text)
    return m.groups() if m else None


def parse_hover(text):
    roof = _after(text, "Roof Facets", r"([\d,]+) ft² (\d+)")
    if not roof:
        raise ValueError("No roof or siding totals were found in this HOVER report.")
    waste = re.search(r"Zero Waste \+5% \+10% \+15% \+20%\s*Area ([\d,]+) ft² ([\d,]+) ft² ([\d,]+) ft² ([\d,]+) ft² ([\d,]+) ft²"
                      r"\s*Squares (\S+) (\S+) (\S+) (\S+) (\S+)", text)
    roof_waste = []
    if waste:
        for k, pct in enumerate((0, 5, 10, 15, 20)):
            roof_waste.append({"waste_pct": pct, "sqft": num(waste.group(1 + k)), "squares": squares(waste.group(6 + k))})

    def length(label):
        g = _after(text, label, r"(?:\d+ )?([\d' \"/]+?)(?:\n|$)")
        return feet(g[0]) if g else None

    siding = re.search(r"Siding & Trim Only\* Area Squares\s*Zero Waste ([\d,]+) ft² (\S+)\s*\+10% ([\d,]+) ft² (\S+)\s*\+18% ([\d,]+) ft² (\S+)", text)
    with_openings = re.search(r"\+ Openings < 20ft² Area Squares\s*Zero Waste ([\d,]+) ft² (\S+)\s*\+10% ([\d,]+) ft² (\S+)\s*\+18% ([\d,]+) ft² (\S+)", text)

    def waste_rows(m):
        if not m:
            return []
        return [{"waste_pct": p, "sqft": num(m.group(1 + 2 * k)), "squares": squares(m.group(2 + 2 * k))}
                for k, p in enumerate((0, 10, 18))]

    pitch = re.search(r"Roof Pitch\* Area Percentage\s*(\d+ ?/ ?12)", text)
    footprint = re.search(r"Footprint Area: ([\d,]+) ft²", text)
    windows = len(set(re.findall(r"\b(W-\d+) \d+\" x \d+\"", text)))
    doors = len(set(re.findall(r"^(D-\d+) \d+\" x \d+\"", text, re.M)))

    def material_total(name):
        m = re.search(r"FACADES\s*" + name + r"\s*Facade Area.*?\nTotal ([\d,]+) ft²", text, re.S)
        return num(m.group(1)) if m else None

    roof_rows = {
        "roof_sqft": num(roof[0]), "roof_facets": int(roof[1]),
        "pitch": pitch.group(1).replace(" ", "") if pitch else None, "roof_waste": roof_waste,
        "eaves_ft": length("Eaves (E)"), "rakes_ft": length("Rakes (RA)"),
        "ridges_hips_ft": length("Ridges (RI)"), "valleys_ft": length("Valleys (V)"),
        "flashing_ft": length("Flashing (F)*"), "step_flashing_ft": length("Step Flashing (SF)*"),
        "drip_edge_ft": length("Drip Edge/Perimeter - -"),
    }
    return {
        "source": "hover", **roof_rows,
        "siding_waste": waste_rows(siding), "siding_with_openings_waste": waste_rows(with_openings),
        "brick_sqft": material_total("Brick"), "stucco_sqft": material_total("Stucco"),
        "windows": windows, "doors": doors,
        "footprint_sqft": num(footprint.group(1)) if footprint else None,
    }


LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"}


def parse(text):
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    for lig, plain in LIGATURES.items():  # PDFs print "soffit" with a single ﬃ character
        text = text.replace(lig, plain)
    if "magicplan" in text.lower() or "SENSOPIA" in text or re.search(r"^WIDTH: .+ • LENGTH:", text, re.M):
        return parse_magicplan(text)
    if "HOVER" in text and "Complete Measurements" in text:
        return parse_hover(text)
    raise ValueError("This doesn't look like a Magicplan or HOVER report. Export the PDF report from the app and try again.")


def pdf_text(data):
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(data))
    if len(reader.pages) > MAX_PAGES:
        raise ValueError(f"That report has over {MAX_PAGES} pages. Export it without photos and try again.")
    return "\n".join((page.extract_text() or "") for page in reader.pages)


# ---- routes -----------------------------------------------------------------------------------
def _office(user=Depends(admin)):
    if user.get("demo_access"):
        raise HTTPException(403, "Sign in as the office to import measurements. Reports can include customer details.")
    return user


def _rows(conn, job_id):
    return [{"id": r["id"], "source": r["source"], "filename": r["filename"], "created_at": r["created_at"],
             "data": json.loads(r["data"])}
            for r in conn.execute("SELECT * FROM job_measurements WHERE job_id=? ORDER BY id DESC", (job_id,))]


@router.get("")
def listing(job_id: int, user=Depends(admin)):
    with closing(connect()) as conn:
        require(conn, "jobs", job_id)
        return {"items": [] if user.get("demo_access") else _rows(conn, job_id),
                "can_import": not user.get("demo_access")}


@router.post("", status_code=201)
async def upload(job_id: int, request: Request, user=Depends(_office)):
    with closing(connect()) as conn:
        require(conn, "jobs", job_id)
    length = request.headers.get("content-length", "")
    if not length.isdigit() or int(length) > MAX_PDF + 16384:
        raise HTTPException(413, "That file is over 40 MB. Export the report without photos and try again.")
    async with request.form(max_files=1, max_fields=1) as form:
        file = form.get("report")
        if not isinstance(file, UploadFile):
            raise HTTPException(422, "Choose the PDF report to import.")
        name = re.sub(r"[^\w .()-]", "", file.filename or "report.pdf")[:120] or "report.pdf"
        data = await file.read(MAX_PDF + 1)
    if len(data) > MAX_PDF:
        raise HTTPException(413, "That file is over 40 MB. Export the report without photos and try again.")
    if not data.startswith(b"%PDF"):
        raise HTTPException(422, "Choose the PDF report from Magicplan or HOVER.")
    try:
        parsed = parse(await run_in_threadpool(pdf_text, data))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception:
        raise HTTPException(422, "That PDF couldn't be read. Export it again from the app and try once more.")
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(connect()) as conn, conn:
        new_id = conn.execute("INSERT INTO job_measurements(job_id,source,filename,data,created_at) VALUES(?,?,?,?,?)",
                              (job_id, parsed["source"], name, json.dumps(parsed), stamp)).lastrowid
    return {"id": new_id, "source": parsed["source"], "filename": name, "created_at": stamp, "data": parsed}


@router.delete("/{item_id}")
def remove(job_id: int, item_id: int, user=Depends(_office)):
    with closing(connect()) as conn, conn:
        if not conn.execute("DELETE FROM job_measurements WHERE id=? AND job_id=?", (item_id, job_id)).rowcount:
            raise HTTPException(404, "Measurements not found")
    return {"removed": item_id}
