"""Turn a spoken (or typed) receiving command into proposed changes. Deterministic; nothing is applied here.

Supported (several per utterance, joined by "and", commas or full stops):
  "Tomato 10 kilograms"                 -> set received quantity
  "Onion fifteen point five kilo"       -> set received quantity (number words, decimals)
  "Change carrot quantity to 8 kg"      -> set received quantity
  "Reject 2 kilograms of potatoes"      -> reject part of a line
  "Confirm cucumber"                    -> confirm ONE line's identity
Commands that would approve or confirm a whole delivery ("confirm all", "approve delivery") are refused.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

UNITS = {"kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg", "kilogramme": "kg",
         "kilogrammes": "kg", "kelo": "kg", "killo": "kg", "g": "g", "gram": "g", "grams": "g", "gm": "g",
         "crate": "crate", "crates": "crate", "box": "box", "boxes": "box", "piece": "pc", "pieces": "pc", "pc": "pc",
         "pcs": "pc", "bunch": "bunch", "bunches": "bunch"}
ONES = {"zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
        "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
        "seventeen": 17, "eighteen": 18, "nineteen": 19, "a": 1, "an": 1,
        # common Hindi/Urdu number words used in Indian English speech
        "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "che": 6, "saat": 7,
        "aath": 8, "nau": 9, "das": 10}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
        "ninety": 90}
FRACTIONS = {"half": 0.5, "quarter": 0.25}
WHOLE_DELIVERY = re.compile(r"\b(all|everything|every\s*thing|whole|entire|delivery|order|everyone|grn|note)\b")
CONFIRM = re.compile(r"\b(confirm|confirmed|verify|verified|ok|okay|approve|approved|correct)\b")
REJECT = re.compile(r"\b(reject|rejected|return|returned|refuse|remove)\b")
CHANGE = re.compile(r"\b(change|update|set|make|correct)\b")


def words_to_numbers(text: str) -> str:
    """'fifteen point five' -> '15.5', 'two and a half' -> '2.5', 'twenty one' -> '21'. Digits stay as they are."""
    tokens = re.findall(r"\d+(?:[.,]\d+)?|[a-z]+|[^\sa-z\d]", text.lower())
    out: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        value = None
        j = i
        if t in TENS:
            value = TENS[t]
            j = i + 1
            if j < len(tokens) and tokens[j] in ONES and ONES[tokens[j]] < 10 and tokens[j] not in ("a", "an", "oh", "do"):
                value += ONES[tokens[j]]
                j += 1
        elif t in ONES and not (t in ("a", "an", "do") and not (i + 1 < len(tokens) and (
                tokens[i + 1] in ("half", "quarter") or tokens[i + 1] in UNITS))):
            # "a", "an" and "do" (Hindi two) are numbers only before "half"/"quarter" or a unit ("do kilo", "a kilo"),
            # so the English words "a" and "do" elsewhere stay words
            value = ONES[t]
            j = i + 1
        elif re.fullmatch(r"\d+(?:[.,]\d+)?", t):
            value = float(t.replace(",", "."))
            j = i + 1
        if value is not None:
            # "point five", "and a half", "half"
            if j + 1 < len(tokens) and tokens[j] == "point" and (tokens[j + 1] in ONES or tokens[j + 1].isdigit()):
                digits = []
                k = j + 1
                while k < len(tokens) and (tokens[k] in ONES and ONES[tokens[k]] < 10 or tokens[k].isdigit()):
                    digits.append(str(ONES.get(tokens[k], tokens[k])))
                    k += 1
                value = float(f"{int(value)}.{''.join(digits)}")
                j = k
            elif j + 2 < len(tokens) and tokens[j] == "and" and tokens[j + 1] in ("a", "an") and tokens[j + 2] in FRACTIONS:
                value = value + FRACTIONS[tokens[j + 2]]
                j += 3
            elif j < len(tokens) and tokens[j] in FRACTIONS and t in ("a", "an"):
                value = FRACTIONS[tokens[j]]
                j += 1
            out.append(f"{value:g}" if isinstance(value, float) else str(value))
            i = j
            continue
        if t in FRACTIONS and (i == 0 or tokens[i - 1] not in ("a", "an")):
            out.append(str(FRACTIONS[t]))
        else:
            out.append(t)
        i += 1
    return " ".join(out)


def _sing(w: str) -> str:
    if w.endswith("oes"):
        return w[:-2]
    if w.endswith("ies"):
        return w[:-3] + "y"
    if w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def match_product(text: str, candidates: list[dict]) -> tuple[dict | None, float]:
    """candidates: [{"key", "name", "aliases": [...]}]. Best fuzzy match on words (handles plurals and accents)."""
    words = [_sing(w) for w in re.findall(r"[a-z]+", text.lower()) if w not in UNITS and len(w) > 1]
    phrase = " ".join(words)
    best, score = None, 0.0
    for c in candidates:
        for alias in [c["name"], c["key"], *c.get("aliases", [])]:
            a = " ".join(_sing(w) for w in re.findall(r"[a-z]+", str(alias).lower()))
            if not a:
                continue
            if f" {a} " in f" {phrase} ":
                s = 1.0
            else:
                n = len(a.split())
                grams = [" ".join(words[i:i + n]) for i in range(max(1, len(words) - n + 1))]
                s = max((SequenceMatcher(None, a, g).ratio() for g in grams), default=0.0)
            if s > score:
                best, score = c, s
    return (best, score) if score >= 0.78 else (None, score)


def parse(text: str, candidates: list[dict]) -> dict:
    """Return {"normalised": str, "proposals": [...], "refused": [...], "unclear": [...]}. Nothing is applied."""
    norm = words_to_numbers(text)
    # split on full stops, commas, semicolons and "and", but never inside a decimal such as "15.5"
    parts = [p.strip() for p in re.split(r"[;,]|(?<!\d)\.|\.(?!\d)|\band\b(?!\s+a\s+half)", norm) if p.strip()]
    proposals, refused, unclear = [], [], []
    for part in parts:
        num = re.search(r"(\d+(?:\.\d+)?)\s*([a-z]+)?", part)
        qty = float(num.group(1)) if num else None
        unit = UNITS.get(num.group(2) or "", None) if num else None
        if unit is None:
            m = re.search(r"\b(" + "|".join(UNITS) + r")\b", part)
            unit = UNITS[m.group(1)] if m else None
        product, score = match_product(part, candidates)
        if CONFIRM.search(part) and not REJECT.search(part) and qty is None:
            if WHOLE_DELIVERY.search(part) or not product:
                refused.append({"text": part, "reason": "Voice can confirm one product at a time. Confirm the delivery with the button."})
                continue
            proposals.append({"action": "confirm", "product_key": product["key"], "name": product["name"], "text": part,
                              "score": round(score, 2)})
            continue
        if WHOLE_DELIVERY.search(part) and (REJECT.search(part) or CHANGE.search(part)):
            refused.append({"text": part, "reason": "Changes to the whole delivery are not accepted by voice."})
            continue
        if not product:
            unclear.append({"text": part, "reason": "No product name recognised."})
            continue
        if qty is None:
            unclear.append({"text": part, "reason": f"No quantity heard for {product['name']}."})
            continue
        if unit == "g":
            qty, unit = qty / 1000.0, "kg"
        action = "reject" if REJECT.search(part) else "set_received"
        proposals.append({"action": action, "product_key": product["key"], "name": product["name"], "qty": qty,
                          "unit": unit or "kg", "unit_heard": unit is not None, "text": part, "score": round(score, 2)})
    return {"normalised": norm, "proposals": proposals, "refused": refused, "unclear": unclear}
