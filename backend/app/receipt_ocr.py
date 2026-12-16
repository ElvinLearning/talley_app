"""Read a store name, total and date off a receipt photo.

Tesseract runs on the app server by default. An optional OpenRouter vision model
requires explicit receipt-specific opt-in as well as a server key.
Results are suggestions only: the person checks the fields before saving.
Only models priced at zero are used, whatever AI_ALLOW_PAID_MODELS says.
"""
import base64
import json
import os
import re
import time
import shutil
from datetime import date, timedelta
from io import BytesIO

import httpx
from PIL import Image, ImageFilter, ImageOps

try:
    import pytesseract
except ImportError:  # pragma: no cover
    pytesseract = None

KNOWN = ["Home Depot", "Lowe's", "Menards", "Ace Hardware", "True Value", "Sherwin-Williams",
         "Benjamin Moore", "Walmart", "Target", "Costco", "Sam's Club", "Ferguson", "84 Lumber",
         "Grainger", "Fastenal", "ABC Supply", "Floor & Decor", "Harbor Freight", "Northern Tool",
         "Amazon", "Staples", "Wawa", "Sunoco", "Shell", "Exxon", "BP"]
MONEY = re.compile(r"\$?\s*(\d{1,3}(?:,\d{3})*|\d+)\s*[.,]\s*(\d{2})(?!\d)")
SKIP_TOTAL = re.compile(r"sub\s*-?\s*total|savings|saved|discount|tax|tip|change|cash\s*back|items?\b", re.I)
TOTAL_RANK = [(re.compile(r"grand\s*total|amount\s*due|balance\s*due|total\s*due", re.I), 3),
              (re.compile(r"\btotal\b", re.I), 2),
              (re.compile(r"\b(visa|mastercard|amex|discover|debit|credit|charge)\b", re.I), 1)]
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def available():
    return pytesseract is not None and shutil.which("tesseract") is not None


def prepare(data):
    with Image.open(BytesIO(data)) as image:
        image = ImageOps.exif_transpose(image).convert("L")
    if max(image.size) < 1800:
        scale = 1800 / max(image.size)
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
    image = ImageOps.autocontrast(image, cutoff=1).filter(ImageFilter.SHARPEN)
    return image


def read_text(data):
    image = prepare(data)
    return pytesseract.image_to_string(image, config="--oem 1 --psm 4", timeout=20)


def money_values(line):
    return [int(whole.replace(",", "")) * 100 + int(cents) for whole, cents in MONEY.findall(line)]


def find_total(lines):
    best = None  # (rank, position, cents)
    for i, line in enumerate(lines):
        if SKIP_TOTAL.search(line):
            continue
        for pattern, rank in TOTAL_RANK:
            if pattern.search(line):
                values = money_values(line) or (money_values(lines[i + 1]) if i + 1 < len(lines) else [])
                if values and values[-1] > 0:
                    cand = (rank, i, values[-1])
                    # Highest-ranked label wins; among equals, the later line (totals sit at the bottom).
                    if best is None or cand[:2] > best[:2]:
                        best = cand
                break
    if best:
        return best[2]
    amounts = [v for line in lines if not SKIP_TOTAL.search(line) for v in money_values(line)]
    return max(amounts) if amounts else None


def valid(y, m, d, today):
    if y < 100:
        y += 2000
    try:
        found = date(y, m, d)
    except ValueError:
        return None
    return found if today - timedelta(days=730) <= found <= today + timedelta(days=1) else None


def find_date(text, today=None):
    today = today or date.today()
    for m, d, y in re.findall(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4}|\d{2})\b", text):
        if found := valid(int(y), int(m), int(d), today):
            return found
    for y, m, d in re.findall(r"\b(20\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})\b", text):
        if found := valid(int(y), int(m), int(d), today):
            return found
    for mon, d, y in re.findall(r"\b([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})\b", text):
        if mon.lower() in MONTHS and (found := valid(int(y), MONTHS[mon.lower()], int(d), today)):
            return found
    return None


def squash(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def find_vendor(lines):
    head = lines[:8]
    flat = squash(" ".join(head))
    for name in KNOWN:
        if squash(name) in flat:
            return name
    for line in head:
        letters = sum(c.isalpha() for c in line)
        if letters >= 3 and letters >= 0.6 * len(line.replace(" ", "")) and not re.search(r"receipt|welcome|thank", line, re.I):
            words = re.sub(r"[^A-Za-z0-9&' .-]", "", line).strip()
            return words.title()[:120] if words.isupper() else words[:120]
    return None


def parse(text, today=None):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    found = find_date(text, today)
    return {"vendor": find_vendor(lines), "amount_cents": find_total(lines),
            "purchased_on": found.isoformat() if found else None}


# ---- OpenRouter free vision models -------------------------------------------------
BASE = "https://openrouter.ai/api/v1"
PREFER = ("qwen", "gemma-3", "gemini", "llama-3.2", "llama-4", "mistral-small", "pixtral", "kimi")
PROMPT = ("Read this store receipt. Reply with only JSON, no other text: "
          '{"vendor": store name or null, "total": final amount paid as a number or null, '
          '"date": purchase date as YYYY-MM-DD or null}. '
          "Use the grand total after tax, not the subtotal. If unsure of a field, use null.")
_vision = {"at": 0.0, "ids": []}


def _key():
    return os.environ.get("OPENROUTER_API_KEY", "").strip()


def external_enabled():
    return os.environ.get("TALLEY_RECEIPT_EXTERNAL_OCR") == "1" and bool(_key())


def free_vision_models():
    if time.time() - _vision["at"] < 3600 and _vision["ids"]:
        return _vision["ids"]
    response = httpx.get(f"{BASE}/models", timeout=15)
    response.raise_for_status()
    ids = []
    for m in response.json().get("data", []):
        arch = m.get("architecture") or {}
        inputs = arch.get("input_modalities") or []
        price = m.get("pricing") or {}
        free = all(str(price.get(k, "1")) in ("0", "0.0") for k in ("prompt", "completion")) and \
            str(price.get("image", "0")) in ("0", "0.0")
        if free and "image" in inputs and "text" in (arch.get("output_modalities") or ["text"]):
            ids.append(m["id"])
    rank = lambda i: next((n for n, p in enumerate(PREFER) if p in i.lower()), len(PREFER))
    ids.sort(key=lambda i: (rank(i), i))
    _vision.update(at=time.time(), ids=ids)
    return ids


def small_jpeg(data):
    with Image.open(BytesIO(data)) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((1600, 1600))
    out = BytesIO()
    image.save(out, "JPEG", quality=85)
    return out.getvalue()


def from_json(text, today=None):
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        raw = json.loads(match.group(0))
    except ValueError:
        return None
    today = today or date.today()
    vendor = raw.get("vendor")
    vendor = str(vendor).strip()[:120] if vendor and str(vendor).strip().lower() not in ("null", "none") else None
    cents = None
    try:
        total = raw.get("total")
        if isinstance(total, str):
            total = total.replace("$", "").replace(",", "").strip()
        cents = round(float(total) * 100) if total not in (None, "") else None
    except (TypeError, ValueError):
        cents = None
    if cents is not None and not 0 < cents <= 100000000:
        cents = None
    found = None
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})$", str(raw.get("date") or ""))
    if m:
        found = valid(int(m[1]), int(m[2]), int(m[3]), today)
    result = {"vendor": vendor, "amount_cents": cents, "purchased_on": found.isoformat() if found else None}
    return result if any(result.values()) else None


def read_with_ai(data, tries=3):
    if not _key():
        return None
    url = "data:image/jpeg;base64," + base64.b64encode(small_jpeg(data)).decode()
    headers = {"Authorization": f"Bearer {_key()}", "X-Title": "Talley receipts",
               "HTTP-Referer": os.environ.get("PUBLIC_URL", "http://localhost")}
    for model in free_vision_models()[:tries]:
        try:
            r = httpx.post(f"{BASE}/chat/completions", headers=headers, timeout=25, json={
                "model": model, "max_tokens": 200, "temperature": 0,
                "messages": [{"role": "user", "content": [{"type": "text", "text": PROMPT},
                                                          {"type": "image_url", "image_url": {"url": url}}]}]})
        except httpx.HTTPError:
            continue
        if r.status_code != 200 or r.json().get("error"):
            continue  # free models are often rate-limited; try the next one
        text = ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        if result := from_json(text):
            return result
    return None


def suggest(data):
    """Keep receipt processing on the server unless external OCR is explicitly enabled."""
    ai = None
    try:
        ai = read_with_ai(data) if external_enabled() else None
    except Exception:
        ai = None
    if ai and all(ai.values()):
        return {**ai, "source": "ai"}
    ocr = parse(read_text(data)) if available() else None
    if not ai and not ocr:
        return None
    merged = {k: (ai or {}).get(k) or (ocr or {}).get(k) for k in ("vendor", "amount_cents", "purchased_on")}
    return {**merged, "source": "ai" if ai else "ocr"}
