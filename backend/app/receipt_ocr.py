"""Read a store name, total and date off a receipt photo with Tesseract.
Suggestions only: the person checks the fields before saving. Nothing leaves the server."""
import re
import shutil
from datetime import date, timedelta
from io import BytesIO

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
