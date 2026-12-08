"""The layer after OCR: turn any model's reading into clean receipt lines, then match each line to a catalogue item.

1. parse_reading(): reads a markdown/HTML table, JSON or plain lines into header fields + lines.
2. normalise numbers (Arabic-Indic digits, thousands separators) and units (كغم -> kg, حبة -> pc).
3. decide from the arithmetic whether a single price column is the unit price or the line total.
4. match_item(): map the supplier's word to a catalogue item by spelling similarity (character n-grams,
   robust to OCR slips) and optionally meaning similarity (multilingual-e5-small embeddings, robust to synonyms).
"""
from __future__ import annotations

import html
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
TASHKEEL = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
BIDI = re.compile(r"[‎‏؜‪-‮⁦-⁩]")

# ---------------------------------------------------------------- catalogue (Arabic incl. Iraqi words, English)
ITEMS: dict[str, list[str]] = {
    "tomato": ["طماطم", "طماطة", "طماطه", "بندورة", "tomato", "tomatoes"],
    "cucumber": ["خيار", "cucumber"],
    "potato": ["بطاطا", "بطاطس", "potato", "potatoes"],
    "onion": ["بصل", "بصل احمر", "بصل ابيض", "onion", "onions"],
    "garlic": ["ثوم", "garlic"],
    "carrot": ["جزر", "carrot", "carrots"],
    "cabbage": ["ملفوف", "لهانة", "لهانه", "كرنب", "cabbage"],
    "cauliflower": ["قرنابيط", "قرنبيط", "زهرة", "cauliflower"],
    "broccoli": ["بروكلي", "بروكولي", "broccoli"],
    "lettuce": ["خس", "lettuce"],
    "spinach": ["سبانخ", "spinach"],
    "eggplant": ["باذنجان", "بيتنجان", "eggplant", "aubergine"],
    "zucchini": ["شجر", "كوسا", "كوسة", "zucchini", "courgette"],
    "bell pepper": ["فلفل حلو", "فلفل رومي", "فليفلة", "bell pepper", "capsicum"],
    "chili pepper": ["فلفل حار", "فلفل اخضر", "chili", "chilli"],
    "okra": ["بامية", "باميه", "okra"],
    "green beans": ["فاصوليا", "لوبيا", "green beans"],
    "peas": ["بزاليا", "بازلاء", "peas"],
    "pumpkin": ["قرع", "شجر احمر", "pumpkin"],
    "sweet potato": ["بطاطا حلوة", "sweet potato"],
    "beetroot": ["شوندر", "شمندر", "beetroot", "beet"],
    "radish": ["فجل", "radish"],
    "turnip": ["شلغم", "لفت", "turnip"],
    "celery": ["كرفس", "celery"],
    "leek": ["كراث", "leek"],
    "parsley": ["كرفس ورق", "معدنوس", "بقدونس", "parsley"],
    "coriander": ["كزبرة", "coriander", "cilantro"],
    "mint": ["نعناع", "mint"],
    "dill": ["شبنت", "شبت", "dill"],
    "mushroom": ["فطر", "مشروم", "mushroom"],
    "corn": ["ذرة", "عرانيس", "corn"],
    "ginger": ["زنجبيل", "ginger"],
    "lemon": ["ليمون", "نومي", "lemon", "lime"],
    "banana": ["موز", "banana", "bananas"],
    "orange": ["برتقال", "orange"],
    "apple": ["تفاح", "apple"],
    "watermelon": ["رقي", "بطيخ", "watermelon"],
    "grapes": ["عنب", "grapes"],
    "chicken": ["دجاج", "chicken"],
}

UNITS = {
    "kg": ["kg", "kgs", "k9", "كغم", "كجم", "كغ", "كيلو", "كيلوغرام", "كفم"],  # كفم: OCR misread of كغم
    "g": ["g", "gm", "غم", "غرام"],
    "pc": ["pc", "pcs", "piece", "حبة", "حبه", "قطعة", "قطعه", "عدد"],
    "crate": ["crate", "box", "صندوق", "كرتون", "قفص"],
    "bunch": ["bunch", "ربطة", "ربطه", "باقة"],
}
UNIT_OF = {alias: unit for unit, aliases in UNITS.items() for alias in aliases}

COLUMN_WORDS = {
    "item": ["الصنف", "المادة", "اسم الصنف", "البيان", "الوصف", "المنتج", "item", "description", "product"],
    "quantity": ["الكمية", "العدد", "الكميه", "qty", "quantity"],
    "unit": ["الوحدة", "unit"],
    "unit_price": ["سعر الوحدة", "السعر الافرادي", "سعر المفرد", "unit price", "rate"],
    "price": ["السعر", "القيمة", "المبلغ", "الاجمالي", "المجموع", "price", "amount", "total"],
}
TOTAL_WORDS = r"(?:المجموع\s*الكلي|الإجمالي|الاجمالي|المجموع|الصافي|المطلوب|grand\s*total|total)"
REF_WORDS = r"(?:رقم\s*الفاتورة|رقم\s*الوصل|رقم\s*الفاتوره|فاتورة\s*رقم|invoice\s*(?:no\.?|number|#)?|receipt\s*(?:no\.?|#)?)"


def normalise_ar(text: str) -> str:
    """Spelling-tolerant form for matching: no diacritics, one alef, ة->ه, ى->ي, no leading ال, lower-case."""
    text = BIDI.sub("", TASHKEEL.sub("", str(text))).translate(DIGITS).lower().strip()
    text = re.sub("[إأآٱ]", "ا", text).replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    text = re.sub(r"\bال(?=\S{2,})", "", text)
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def number(value) -> float | None:
    """'٢،٠٠٠' -> 2000, '1,500.00' -> 1500, '13,250 د.ع' -> 13250."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = BIDI.sub("", str(value)).translate(DIGITS).replace("٬", ",").replace("٫", ".").replace("،", ",")
    match = re.search(r"\d[\d,\s]*(?:\.\d+)?", text)
    if not match:
        return None
    raw = re.sub(r"\s", "", match[0])
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", raw):
        raw = raw.replace(",", "")
    elif "," in raw:  # a lone comma is a decimal comma ("2,5")
        raw = raw.replace(",", ".", 1).replace(",", "")
    try:
        return float(raw)
    except ValueError:
        return None


def unit_in(text: str) -> str | None:
    for word in normalise_ar(text).split():
        if word in UNIT_OF:
            return UNIT_OF[word]
    for alias, unit in UNIT_OF.items():  # "2kg", "٢كغم"
        if re.search(rf"\d\s*{re.escape(alias)}\b", BIDI.sub("", str(text)).translate(DIGITS).lower()):
            return unit
    return None


# ---------------------------------------------------------------- reading -> rows

def _table_rows(text: str) -> list[list[str]]:
    rows = []
    if "<tr" in text.lower():
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S | re.I):
            cells = [html.unescape(re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S | re.I)]
            if any(cells):
                rows.append(cells)
    for line in text.splitlines():
        if line.count("|") >= 2:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", c) or not c for c in cells):
                rows.append(cells)
    return rows


def _column_kind(cell: str) -> str | None:
    norm = normalise_ar(cell)
    for kind in ("unit_price", "item", "quantity", "unit", "price"):
        if any(normalise_ar(word) == norm or normalise_ar(word) in norm.split() or norm.startswith(normalise_ar(word)) for word in COLUMN_WORDS[kind]):
            return kind
    return None


def _lines_from_table(rows: list[list[str]]) -> list[dict]:
    header_at, kinds = None, []
    for i, row in enumerate(rows):
        kinds = [_column_kind(c) for c in row]
        if "item" in kinds and sum(k is not None for k in kinds) >= 2:
            header_at = i
            break
    if header_at is None:
        return []
    lines = []
    for row in rows[header_at + 1:]:
        cells = dict(zip(kinds, row))
        item = cells.get("item", "").strip()
        if re.search(TOTAL_WORDS, " ".join(row), re.I):
            continue
        if not item and not any(re.search(r"[\d٠-٩]", c) for c in row):
            continue  # blank row; a row with numbers but no readable item name stays visible for review
        qty_text = cells.get("quantity", "")
        lines.append({
            "item": item,
            "quantity": number(qty_text),
            "unit": unit_in(cells.get("unit", "") or qty_text) or unit_in(item),
            "unit_price": number(cells.get("unit_price")),
            "line_total": number(cells.get("price")),
            "source": " | ".join(row),
        })
    return lines


def _header_from_text(text: str) -> dict:
    flat = BIDI.sub("", text).translate(DIGITS)
    plain = [re.sub(r"<[^>]+>|[#*|]", " ", l).strip() for l in flat.splitlines()]
    plain = [re.sub(r"\s+", " ", l) for l in plain if l.strip(" -:")]
    header = {"supplier": None, "reference": None, "date": None, "currency": None, "subtotal": None, "tax": None, "total": None}
    for line in plain:
        if not header["reference"] and (m := re.search(REF_WORDS + r"\s*[:#.]?\s*([A-Za-z]*-?\d[\w-]*)", line, re.I)):
            header["reference"] = m[1]
        if not header["date"] and (m := re.search(r"\b(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})\b|\b(\d{1,2})[-/.](\d{1,2})[-/.](20\d\d)\b", line)):
            y, mo, d = (m[1], m[2], m[3]) if m[1] else (m[6], m[5], m[4])
            if 1 <= int(mo) <= 12 and 1 <= int(d) <= 31:
                header["date"] = f"{y}-{int(mo):02d}-{int(d):02d}"
        if re.search(TOTAL_WORDS, line, re.I) and not re.search(r"(?:الفرعي|sub)", line, re.I):
            value = number(re.split(TOTAL_WORDS, line, maxsplit=1, flags=re.I)[-1]) or number(line)
            if value:
                header["total"] = value
        if not header["currency"] and re.search(r"\bIQD\b|د\.?\s*ع|دينار", line):
            header["currency"] = "IQD"
    for line in plain[:4]:  # supplier: first line that is a name, not a label or number
        if re.search(r"[A-Za-z؀-ۿ]{3}", line) and not re.search(REF_WORDS + "|" + TOTAL_WORDS + r"|التاريخ|date|وصل|فاتورة|receipt|invoice", line, re.I):
            header["supplier"] = line.strip(" -:")
            break
    return header


def parse_reading(text: str) -> dict:
    """Any model output -> {"supplier", "reference", "date", "currency", "subtotal", "tax", "total", "lines": [...]}."""
    data = None
    cleaned = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start >= 0 and end > start and "<t" not in cleaned:
        try:
            data = json.loads(re.sub(r"```(?:json)?", "", cleaned[start:end + 1]))
        except json.JSONDecodeError:
            data = None
    if isinstance(data, dict):
        lines = [{
            "item": str(l.get("item") or "").strip(), "quantity": number(l.get("quantity")),
            "unit": unit_in(str(l.get("unit") or "")) or (str(l.get("unit")) if l.get("unit") else None),
            "unit_price": number(l.get("unit_price")), "line_total": number(l.get("line_total")), "source": "",
        } for l in data.get("lines") or [] if isinstance(l, dict)]
        header = {k: data.get(k) for k in ("supplier", "reference", "date", "currency")}
        header.update({k: number(data.get(k)) for k in ("subtotal", "tax", "total")})
    else:
        lines = _lines_from_table(_table_rows(cleaned))
        header = _header_from_text(cleaned)
    return {**header, "lines": flag_tiny_amounts(fix_prices(lines, header.get("subtotal") or header.get("total")))}


# ---------------------------------------------------------------- text boxes (PP-OCRv5, EasyOCR) -> rows -> lines

_LETTERS = re.compile(r"[A-Za-z؀-ۿ]")
_ARABIC_LETTER = re.compile(r"[؀-ۿ]")
_NOT_A_LINE = re.compile(REF_WORDS + r"|التاريخ|date|هاتف|phone|tel|شكرا|thank|وصل\s*شراء|fictional|sample", re.I)


def group_boxes(boxes: list[dict]) -> list[dict]:
    """Text boxes [{"text", "score", "box": 4 points}] -> visual rows, top to bottom.
    Boxes join a row when their vertical centres are within about half a text height. Cells are put in reading
    order: right to left when most of the row is Arabic, else left to right."""
    items = []
    for b in boxes:
        ys, xs = [p[1] for p in b["box"]], [p[0] for p in b["box"]]
        items.append({**b, "cy": sum(ys) / 4, "cx": sum(xs) / 4, "h": max(8, max(ys) - min(ys))})
    rows: list[list[dict]] = []
    for item in sorted(items, key=lambda i: i["cy"]):
        row = rows[-1] if rows else None
        if row and abs(sum(i["cy"] for i in row) / len(row) - item["cy"]) < 0.5 * min(item["h"], max(i["h"] for i in row)):
            row.append(item)
        else:
            rows.append([item])
    out = []
    for row in rows:
        arabic = sum(bool(_ARABIC_LETTER.search(i["text"])) for i in row) * 2 >= len(row)
        cells = sorted(row, key=lambda i: -i["cx"] if arabic else i["cx"])
        out.append({"cells": [c["text"].strip() for c in cells], "score": min(c.get("score", 1.0) for c in cells),
                    "text": " | ".join(c["text"].strip() for c in cells), "rtl": arabic})
    return out


_ALEF_ONE = re.compile(r"(?:^|\s)[اأ]\s*(?=" + "|".join(sorted((re.escape(a) for a in UNIT_OF if not a.isascii()), key=len, reverse=True)) + ")")


def _ocr_digit_slips(cell: str) -> tuple[str, list[str]]:
    """Two repairs, each reported on the row so the row stays marked 'check': '١' read as the letter 'ا' in front of a
    unit ('ا كغم' -> '1 كغم', seen with PP-OCRv5 on the Abu Ali receipt), and two separators in a row ('١،٫٥٠٠' ->
    '1,500', produced by the ONNX port where PaddleOCR itself read '١،٥٠٠')."""
    notes = []
    if _ALEF_ONE.search(cell):
        cell = _ALEF_ONE.sub(" 1 ", cell, count=1)
        notes.append("read 'ا' before the unit as 1")
    fixed = re.sub(r"(\d)[,.،٫٬]{2,}(\d)", r"\1,\2", BIDI.sub("", cell).translate(DIGITS))
    if fixed != BIDI.sub("", cell).translate(DIGITS):
        notes.append("joined a doubled separator in a number")
    return fixed, notes


def _row_numbers(cells: list[str], notes: list[str] | None = None) -> list[float]:
    found = []
    for cell in cells:
        cell, slips = _ocr_digit_slips(cell)
        if notes is not None:
            notes.extend(slips)
        flat = BIDI.sub("", cell).translate(DIGITS).replace("٬", ",").replace("٫", ".").replace("،", ",")
        for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", flat):
            value = number(m[0])
            if value is not None:
                found.append(value)
    return found


def _assign(nums: list[float]) -> tuple[float | None, float | None, float | None, str | None]:
    """Numbers in reading order -> (quantity, unit price, line total, doubt). Arithmetic decides when it can."""
    if len(nums) >= 3:
        for i, q in enumerate(nums):
            for j, p in enumerate(nums):
                for k, t in enumerate(nums):
                    if len({i, j, k}) == 3 and q and p and abs(q * p - t) <= max(1.0, 0.01 * t):
                        return q, p, t, None
        return nums[0], nums[1], nums[-1], "quantity x price does not give any of the numbers on the row"
    if len(nums) == 2:
        return nums[0], None, nums[1], None  # fix_prices() decides unit price vs line total
    if len(nums) == 1:
        return nums[0], None, None, "only one number on the row"
    return None, None, None, "no numbers on the row"


def parse_rows(rows: list[dict]) -> dict:
    """Rows from a text-box reader -> the same dict as parse_reading(). Every row between the column headings and the
    total that has an item word or a number becomes a line, even when fields are missing, so nothing silently drops."""
    header = _header_from_text("\n".join(r["text"].replace(" | ", " ") for r in rows))
    start = next((i + 1 for i, r in enumerate(rows)
                  if (kinds := [_column_kind(c) for c in r["cells"]]) and "item" in kinds and sum(k is not None for k in kinds) >= 2), None)
    lines, used = [], set()
    for i, row in enumerate(rows):
        flat = BIDI.sub("", row["text"]).translate(DIGITS)
        if re.search(TOTAL_WORDS, flat, re.I):
            if start is not None and i >= start:
                break
            continue
        in_table = start is not None and i >= start
        slips: list[str] = []
        nums = _row_numbers(row["cells"], slips)
        if not in_table and (start is not None or not nums or not _LETTERS.search(flat) or _NOT_A_LINE.search(flat)):
            continue
        if not in_table and len(nums) == 1 and re.fullmatch(r"\D*\d[\d,./-]*\D*", flat):
            continue
        words = [c for c in row["cells"] if _LETTERS.search(c) and not re.search(r"[\d٠-٩]", c) and not _ALEF_ONE.search(c)]
        item = " ".join(w for w in words if not unit_in(w) or len(normalise_ar(w).split()) > 1).strip()
        if not item:  # "طماطم 2" in one cell: take the words before the number
            item = re.sub(r"[\d٠-٩][\d٠-٩,.،٫٬]*", " ", " ".join(c for c in row["cells"] if _LETTERS.search(c))).strip()
            item = " ".join(w for w in item.split() if w.lower() not in UNIT_OF)
        q, p, t, doubt = _assign(nums)
        unit = next((u for c in row["cells"] if (u := unit_in(_ocr_digit_slips(c)[0]))), None)
        lines.append({"item": item, "quantity": q, "unit": unit, "unit_price": p, "line_total": t,
                      "source": row["text"], "doubt": "; ".join(filter(None, [doubt, *slips])) or None,
                      "ocr_score": row.get("score")})
        used.add(i)
    data = {**header, "lines": flag_tiny_amounts(fix_prices(lines, header.get("subtotal") or header.get("total")))}
    data["unused_rows"] = [r["text"] for i, r in enumerate(rows) if i not in used]
    return data


def line_warnings(line: dict) -> list[str]:
    """Plain reasons a structured row needs a person, shown next to the row and on the warnings tab."""
    notes = []
    if not (line.get("item") or "").strip():
        notes.append("no item name")
    for field, label in (("quantity", "quantity"), ("unit", "unit"), ("unit_price", "unit price"), ("line_total", "line total")):
        if line.get(field) in (None, ""):
            notes.append(f"no {label}")
    q, p, t = line.get("quantity"), line.get("unit_price"), line.get("line_total")
    if isinstance(q, (int, float)) and isinstance(p, (int, float)) and isinstance(t, (int, float)) and abs(q * p - t) > max(1.0, 0.01 * t):
        notes.append(f"{q:g} x {p:,.0f} = {q * p:,.0f}, not {t:,.0f}")
    if line.get("doubt"):
        notes.append(line["doubt"])
    if line.get("ocr_score") is not None and line["ocr_score"] < 0.8:
        notes.append(f"low OCR confidence {line['ocr_score']:.2f}")
    return notes


def flag_tiny_amounts(lines: list[dict]) -> list[dict]:
    """A line total far below the receipt's other line totals usually means OCR dropped a digit ('2,00' for 2,000).
    Flag it for a person; never change the number."""
    totals = sorted(l["line_total"] for l in lines if isinstance(l.get("line_total"), (int, float)) and l["line_total"] > 0)
    if len(totals) >= 3:
        median = totals[len(totals) // 2]
        for l in lines:
            t = l.get("line_total")
            if isinstance(t, (int, float)) and 0 < t < median / 50:
                l["doubt"] = "; ".join(filter(None, [l.get("doubt"), f"amount {t:g} is far below the other lines (a digit may be missing)"]))
    return lines


def fix_prices(lines: list[dict], document_total: float | None) -> list[dict]:
    """With one price column, the arithmetic says whether it is a unit price or a line total."""
    for line in lines:
        qty, unit_price, total = line.get("quantity"), line.get("unit_price"), line.get("line_total")
        if qty and unit_price and not total:
            line["line_total"] = qty * unit_price
        elif qty and total and not unit_price:
            line["unit_price"] = round(total / qty, 2)
    if document_total and lines and all(l.get("quantity") and l.get("line_total") for l in lines):
        as_totals = sum(l["line_total"] for l in lines)
        as_unit_prices = sum(l["line_total"] * l["quantity"] for l in lines)  # if the column was really a unit price
        # swap only on clear evidence: read as unit prices the lines add up to the total (within 2%) and as
        # line totals they do not. One misread number must not flip every row.
        close = max(1.0, 0.02 * document_total)
        if abs(as_unit_prices - document_total) <= close < abs(as_totals - document_total):
            for l in lines:
                l["unit_price"], l["line_total"] = l["line_total"], l["line_total"] * l["quantity"]
    return lines


# ---------------------------------------------------------------- matching to the catalogue

# Ported unchanged from IMS_ec2/app/postprocess.py except: learned aliases live in the Qi data folder, and the
# product catalogue (set_catalog) adds its own names and aliases so matching follows the configured catalogue.
from qi.config import settings as _settings  # noqa: E402

LEARNED = Path(_settings.data_dir) / "learned_aliases.json"
_CATALOG: dict[str, list[str]] = {}
_RESTRICT = False


def _load_aliases() -> list[tuple[str, str, str]]:
    items = {key: list(aliases) for key, aliases in ITEMS.items()}
    for key, words in _CATALOG.items():
        items.setdefault(key, []).extend(words)
    if _RESTRICT and _CATALOG:   # only match to products the catalogue actually has
        items = {k: v for k, v in items.items() if k in _CATALOG}
    if LEARNED.exists():  # receipt words a person corrected before (slide 29: "learns each fix")
        for word, key in json.loads(LEARNED.read_text(encoding="utf-8")).items():
            if key in items:
                items[key].append(word)
    return [(key, alias, normalise_ar(alias)) for key, aliases in items.items() for alias in aliases]


def set_catalog(products: dict[str, list[str]], restrict: bool = True) -> None:
    """products: key -> [name, aliases...]. With restrict, receipt words only match catalogue products."""
    global ALIASES, _CATALOG, _RESTRICT
    _CATALOG, _RESTRICT = {k: [w for w in v if w] for k, v in products.items()}, restrict
    ALIASES = _load_aliases()


ALIASES = _load_aliases()


def learn(word: str, key: str) -> None:
    """Remember that this receipt word means this catalogue item."""
    global ALIASES
    LEARNED.parent.mkdir(parents=True, exist_ok=True)
    known = json.loads(LEARNED.read_text(encoding="utf-8")) if LEARNED.exists() else {}
    known[word.strip()] = key
    LEARNED.write_text(json.dumps(known, ensure_ascii=False, indent=1), encoding="utf-8")
    ALIASES = _load_aliases()


# Arabic letters that differ only by their dots; OCR often drops or moves a dot.
SKELETON = str.maketrans({
    **dict.fromkeys("بتثنيئ", "ٮ"), **dict.fromkeys("جحخ", "ح"), **dict.fromkeys("دذ", "د"),
    **dict.fromkeys("رز", "ر"), **dict.fromkeys("سش", "س"), **dict.fromkeys("صض", "ص"),
    **dict.fromkeys("طظ", "ط"), **dict.fromkeys("عغ", "ع"), **dict.fromkeys("فق", "ف"), **dict.fromkeys("هة", "ه"),
})


def skeleton(text: str) -> str:
    return text.translate(SKELETON)


def _ngrams(text: str, n: int = 2) -> set[str]:
    text = f" {text} "
    return {text[i:i + n] for i in range(len(text) - n + 1)}


def spelling_score(a: str, b: str) -> float:
    """0-1. Mix of character bigram overlap and edit similarity, so a dropped dot or letter still scores high."""
    if not a or not b:
        return 0.0
    ga, gb = _ngrams(a), _ngrams(b)
    dice = 2 * len(ga & gb) / (len(ga) + len(gb))
    return 0.5 * dice + 0.5 * SequenceMatcher(None, a, b).ratio()


def match_spelling(name: str) -> tuple[str | None, float, str]:
    norm = normalise_ar(name)
    words = [w for w in norm.split() if len(w) > 1]
    best = (None, 0.0, "")
    for key, alias, alias_norm in ALIASES:
        # score the whole name, and each word in it ("طماطم محلي" -> "طماطم")
        score = max([spelling_score(norm, alias_norm)] + [spelling_score(w, alias_norm) * 0.97 for w in words])
        via = alias
        # same letter shapes with the dots ignored ("يصل" -> "بصل", "مور" -> "موز"): a likely OCR dot slip
        if score < 0.9 and any(skeleton(w) == skeleton(alias_norm) for w in [norm, *words]) and len(alias_norm) >= 3:
            score, via = 0.9, f"{alias}, dots ignored"
        if score > best[1]:
            best = (key, score, via)
    return best


class MeaningMatcher:
    """multilingual-e5-small sentence embeddings; cosine similarity to every alias."""

    def __init__(self, path: Path) -> None:
        import torch
        from transformers import AutoModel, AutoTokenizer

        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(path)
        self.model = AutoModel.from_pretrained(path).eval()
        self.keys = [key for key, _, _ in ALIASES]
        self.aliases = [alias for _, alias, _ in ALIASES]
        self.alias_vectors = self._embed([f"query: {a}" for a in self.aliases])

    def _embed(self, texts: list[str]):
        torch = self.torch
        with torch.inference_mode():
            batch = self.tokenizer(texts, padding=True, truncation=True, max_length=32, return_tensors="pt")
            out = self.model(**batch).last_hidden_state
            mask = batch["attention_mask"].unsqueeze(-1).float()
            vectors = (out * mask).sum(1) / mask.sum(1)
            return torch.nn.functional.normalize(vectors, dim=-1)

    def match(self, name: str) -> tuple[str | None, float, str]:
        scores = (self._embed([f"query: {name}"]) @ self.alias_vectors.T)[0]
        best = int(scores.argmax())
        return self.keys[best], float(scores[best]), self.aliases[best]


def match_item(name: str, meaning: MeaningMatcher | None = None, accept: float = 0.72) -> dict:
    """Best catalogue item for a receipt word. 'review' when neither method is confident."""
    key, score, alias = match_spelling(name)
    result = {"catalogue_item": key, "score": round(score, 2), "via": f"spelling ({alias})"}
    if meaning is not None:
        m_key, m_score, m_alias = meaning.match(name)
        # e5 cosine scores sit higher (~0.8-0.95); rescale to the spelling range before comparing
        m_scaled = max(0.0, (m_score - 0.80) / 0.15)
        if m_scaled > score:
            result = {"catalogue_item": m_key, "score": round(m_scaled, 2), "via": f"meaning ({m_alias})"}
    result["status"] = "matched" if result["score"] >= accept else "review"
    return result
