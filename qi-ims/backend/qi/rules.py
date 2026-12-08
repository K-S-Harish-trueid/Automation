"""Deterministic receiving rules: unit conversion, receipt-vs-delivery comparison, confirmation checks.

No model decides anything here. Every number shown to the receiver comes from these functions.
"""
from __future__ import annotations

QTY_TOLERANCE_ABS = 0.05      # kg: weighing noise allowed before a quantity counts as a mismatch
QTY_TOLERANCE_REL = 0.005     # 0.5 %
QUALITY_ISSUES = {"damaged", "rotten", "mixed", "uncertain", "image_insufficient"}


def to_base(qty: float | None, unit: str | None, product: dict | None) -> float | None:
    """Convert a quantity to the product's base unit using approved catalogue conversions only.
    Returns None when the unit is unknown for that product (the line then needs a person)."""
    if qty is None:
        return None
    if not product:
        return qty if unit in (None, "", "kg") else None
    base = product.get("unit") or "kg"
    if unit in (None, "", base):
        return qty
    if unit == "g" and base == "kg":
        return qty / 1000.0
    conv = product.get("conversions") or {}
    if unit in conv:
        return qty * float(conv[unit])
    return None


def tolerance(expected: float) -> float:
    return max(QTY_TOLERANCE_ABS, abs(expected) * QTY_TOLERANCE_REL)


def compare(lines: list[dict], products: dict[str, dict], has_receipt: bool) -> dict:
    """Group lines by product and compare billed (receipt) with received/accepted.

    Each delivery line can carry both sides (billed_* from the receipt, received_qty from the receiver).
    Result rows: {product_key, name, billed, received, accepted, rejected, unit, status, issues[]}.
    status: ok | missing | extra | short | over | unit_unknown | unidentified | quality | pending
    """
    rows = []
    summary = {"ok": 0, "missing": 0, "extra": 0, "short": 0, "over": 0, "quality": 0, "pending": 0,
               "unidentified": 0, "unit_unknown": 0}
    for line in lines:
        product = products.get(line.get("product_key") or "")
        billed = to_base(line.get("billed_qty"), line.get("billed_unit"), product) if line.get("billed_qty") is not None else None
        received = line.get("received_qty")
        issues = []
        if not product:
            status = "unidentified"
            issues.append("not matched to a catalogue product")
        elif line.get("billed_qty") is not None and billed is None:
            status = "unit_unknown"
            issues.append(f"no approved conversion from '{line.get('billed_unit')}' to {product['unit']}")
        elif has_receipt and billed is not None and (received is None):
            status = "pending" if line.get("decision") == "pending" else "missing"
            issues.append("on the receipt; quantity received not entered yet" if status == "pending"
                          else "on the receipt but not received")
        elif has_receipt and billed is not None and received is not None and received <= 0 and billed > 0:
            status = "missing"
            issues.append("on the receipt but not received")
        elif has_receipt and billed is None and received is not None:
            status = "extra"
            issues.append("received but not on the receipt")
        elif has_receipt and billed is not None and received is not None and received < billed - tolerance(billed):
            status = "short"
            issues.append(f"{billed - received:g} {product['unit']} less than billed")
        elif has_receipt and billed is not None and received is not None and received > billed + tolerance(billed):
            status = "over"
            issues.append(f"{received - billed:g} {product['unit']} more than billed")
        elif received is None:
            status = "pending"
            issues.append("quantity not entered")
        else:
            status = "ok"
        q = line.get("quality") or "not_checked"
        if q in QUALITY_ISSUES:
            issues.append({"damaged": "visible damage", "rotten": "visible rot or mould", "mixed": "mixed quality",
                           "uncertain": "quality uncertain", "image_insufficient": "photo not good enough to judge"}[q])
            if status == "ok":
                status = "quality"
        if line.get("identity") != "confirmed" and product:
            issues.append("identity not confirmed")
        price = line.get("billed_price")
        rows.append({
            "line_id": line.get("id"), "product_key": line.get("product_key"),
            "name": product["name"] if product else line.get("name"), "unit": product["unit"] if product else (line.get("unit") or "kg"),
            "billed": billed, "billed_text": line.get("billed_text"), "billed_price": price,
            "received": received, "accepted": line.get("accepted_qty"), "rejected": line.get("rejected_qty"),
            "quality": q, "decision": line.get("decision"), "status": status, "issues": issues,
            "billed_value": round(line["billed_qty"] * price, 2) if price is not None and line.get("billed_qty") is not None else None,
            "accepted_value": round((line.get("accepted_qty") or 0) / (billed or line.get("billed_qty") or 1) * (line["billed_qty"] * price), 2)
            if price is not None and line.get("billed_qty") and line.get("accepted_qty") is not None else None,
        })
        summary[status] = summary.get(status, 0) + 1
    return {"rows": rows, "summary": summary}


def receipt_arithmetic(receipt: dict | None) -> list[dict]:
    """Checks on the receipt itself: line qty x price = line total; lines add up to the document total."""
    if not receipt:
        return []
    out = []
    lines = receipt.get("lines") or []
    for i, l in enumerate(lines, 1):
        q, p, t = l.get("quantity"), l.get("unit_price"), l.get("line_total")
        if None not in (q, p, t) and abs(q * p - t) > max(1.0, 0.01 * t):
            out.append({"level": "warn", "text": f"Receipt line {i}: {q:g} x {p:,.2f} = {q * p:,.2f}, but the line total says {t:,.2f}."})
    total = receipt.get("subtotal") or receipt.get("total")
    sums = [l.get("line_total") for l in lines if isinstance(l.get("line_total"), (int, float))]
    if total and sums:
        s = sum(sums)
        if abs(s - total) > max(1.0, 0.005 * total):
            out.append({"level": "warn", "text": f"Receipt lines add up to {s:,.2f}; the document total is {total:,.2f}."})
    return out


def confirm_problems(delivery: dict, lines: list[dict], products: dict[str, dict]) -> list[str]:
    """Everything that blocks confirmation. Empty list = can confirm."""
    p = []
    if not delivery.get("vendor_id"):
        p.append("Select the vendor.")
    if not lines:
        p.append("Add at least one product.")
    if delivery["mode"] == "receipt" and not (delivery.get("receipt_ref") or "").strip():
        p.append("Enter the receipt number.")
    for i, l in enumerate(lines, 1):
        name = l.get("name") or f"line {i}"
        if not l.get("product_key") or l["product_key"] not in products:
            p.append(f"{name}: choose the catalogue product.")
            continue
        if l.get("identity") != "confirmed":
            p.append(f"{name}: confirm the product identity.")
        if l.get("decision") == "pending":
            p.append(f"{name}: accept, partially accept or reject.")
            continue
        rec, acc, rej = l.get("received_qty"), l.get("accepted_qty"), l.get("rejected_qty")
        if l["decision"] == "reject" and (rec is None or rec == 0) and l.get("billed_qty") is not None:
            if not (l.get("reject_reason") or "").strip():
                p.append(f"{name}: give a reason for rejecting it.")
            continue
        if rec is None:
            p.append(f"{name}: enter the measured quantity received.")
            continue
        acc = acc or 0.0
        rej = rej or 0.0
        if acc < 0 or rej < 0:
            p.append(f"{name}: quantities cannot be negative.")
        if abs(acc + rej - rec) > 1e-6:
            p.append(f"{name}: accepted ({acc:g}) + rejected ({rej:g}) must equal received ({rec:g}).")
        if rej > 0 and not (l.get("reject_reason") or "").strip():
            p.append(f"{name}: give a reason for the rejected quantity.")
        if (l.get("quality") in ("not_checked",)) and acc > 0:
            p.append(f"{name}: record the visible quality (AI check or manual).")
        if l.get("quality") == "rotten" and acc > 0 and not (l.get("reject_reason") or "").strip():
            p.append(f"{name}: marked rotten; reject it or note why it is accepted.")
    return p


def decision_for(received: float | None, accepted: float | None) -> str:
    if received is None or accepted is None:
        return "pending"
    if accepted <= 0:
        return "reject"
    if accepted + 1e-9 < received:
        return "partial"
    return "accept"
