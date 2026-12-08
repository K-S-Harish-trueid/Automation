"""Deterministic receiving rules (qi/rules.py): unit conversion, receipt comparison, confirmation checks."""
from qi import rules

P = {
    "tomato": {"key": "tomato", "name": "Tomato", "unit": "kg", "conversions": {"crate": 20}},
    "onion": {"key": "onion", "name": "Onion", "unit": "kg", "conversions": {"sack": 25}},
    "okra": {"key": "okra", "name": "Okra", "unit": "kg", "conversions": {}},
}


def line(i, key, billed=None, unit="kg", received=None, accepted=None, rejected=None, decision="pending",
         quality="good", identity="confirmed", reason=None):
    return {"id": i, "product_key": key, "name": P[key]["name"] if key in P else "Unknown", "billed_qty": billed,
            "billed_unit": unit, "billed_price": None, "received_qty": received, "accepted_qty": accepted,
            "rejected_qty": rejected, "decision": decision, "quality": quality, "identity": identity,
            "reject_reason": reason}


def status(lines, receipt=True):
    return {r["product_key"]: r["status"] for r in rules.compare(lines, P, receipt)["rows"]}


def test_unit_conversion():
    assert rules.to_base(2, "crate", P["tomato"]) == 40
    assert rules.to_base(500, "g", P["tomato"]) == 0.5
    assert rules.to_base(3, "kg", P["tomato"]) == 3
    assert rules.to_base(1, "sack", P["tomato"]) is None        # no approved conversion -> a person decides
    assert rules.to_base(None, "kg", P["tomato"]) is None


def test_ok_short_over_with_tolerance():
    s = status([line(1, "tomato", 10, received=10.04), line(2, "onion", 10, received=9), line(3, "okra", 5, received=6)])
    assert s == {"tomato": "ok", "onion": "short", "okra": "over"}


def test_missing_and_extra():
    s = status([line(1, "tomato", 10, received=0), line(2, "onion", None, received=4)])
    assert s == {"tomato": "missing", "onion": "extra"}
    # billed, nothing entered and decision not pending -> missing
    assert status([line(1, "tomato", 10, decision="reject")]) == {"tomato": "missing"}
    # billed and still pending -> pending (receiver has not weighed it yet)
    assert status([line(1, "tomato", 10)]) == {"tomato": "pending"}


def test_unit_conversion_in_comparison():
    rows = rules.compare([line(1, "tomato", 2, unit="crate", received=40)], P, True)["rows"]
    assert rows[0]["billed"] == 40 and rows[0]["status"] == "ok"
    rows = rules.compare([line(1, "tomato", 2, unit="crate", received=38)], P, True)["rows"]
    assert rows[0]["status"] == "short" and "2 kg less than billed" in rows[0]["issues"]


def test_unit_unknown_and_unidentified():
    s = rules.compare([line(1, "okra", 2, unit="crate", received=10), {**line(2, "tomato", None, received=1), "product_key": None}], P, True)
    assert [r["status"] for r in s["rows"]] == ["unit_unknown", "unidentified"]


def test_quality_issue_status():
    assert status([line(1, "tomato", 10, received=10, quality="damaged")]) == {"tomato": "quality"}


def test_without_receipt_never_reports_missing_or_extra():
    assert status([line(1, "tomato", None, received=10)], receipt=False) == {"tomato": "ok"}


def test_summary_counts():
    summary = rules.compare([line(1, "tomato", 10, received=10), line(2, "onion", 10, received=5)], P, True)["summary"]
    assert summary["ok"] == 1 and summary["short"] == 1


DELIVERY = {"vendor_id": 1, "mode": "no_receipt", "receipt_ref": None}


def test_confirmation_checks():
    assert rules.confirm_problems({**DELIVERY, "vendor_id": None}, [], P) == ["Select the vendor.", "Add at least one product."]
    assert rules.confirm_problems({**DELIVERY, "mode": "receipt"}, [line(1, "tomato", received=1, accepted=1, rejected=0, decision="accept")], P) == \
        ["Enter the receipt number."]
    p = rules.confirm_problems(DELIVERY, [line(1, "tomato", identity="suggested")], P)
    assert "Tomato: confirm the product identity." in p and "Tomato: accept, partially accept or reject." in p
    p = rules.confirm_problems(DELIVERY, [line(1, "tomato", received=10, accepted=6, rejected=4, decision="partial")], P)
    assert p == ["Tomato: give a reason for the rejected quantity."]
    p = rules.confirm_problems(DELIVERY, [line(1, "tomato", received=10, accepted=6, rejected=3, decision="partial", reason="x")], P)
    assert p == ["Tomato: accepted (6) + rejected (3) must equal received (10)."]
    p = rules.confirm_problems(DELIVERY, [line(1, "tomato", received=10, accepted=10, rejected=0, decision="accept", quality="not_checked")], P)
    assert p == ["Tomato: record the visible quality (AI check or manual)."]
    p = rules.confirm_problems(DELIVERY, [line(1, "tomato", received=10, accepted=10, rejected=0, decision="accept", quality="rotten")], P)
    assert p == ["Tomato: marked rotten; reject it or note why it is accepted."]
    assert rules.confirm_problems(DELIVERY, [line(1, "tomato", received=10, accepted=10, rejected=0, decision="accept")], P) == []


def test_missing_item_rejected_with_reason_can_confirm():
    l = line(1, "tomato", 10, decision="reject", accepted=0, rejected=0)
    assert rules.confirm_problems(DELIVERY, [l], P) == ["Tomato: give a reason for rejecting it."]
    assert rules.confirm_problems(DELIVERY, [{**l, "reject_reason": "not delivered"}], P) == []


def test_receipt_arithmetic():
    r = {"lines": [{"quantity": 2, "unit_price": 750, "line_total": 1500}, {"quantity": 3, "unit_price": 100, "line_total": 500}],
         "total": 2000}
    out = rules.receipt_arithmetic(r)
    assert len(out) == 1 and "Receipt line 2" in out[0]["text"]
    assert rules.receipt_arithmetic({"lines": [{"line_total": 100}], "total": 300})[0]["text"].startswith("Receipt lines add up to 100")


def test_decision_for():
    assert rules.decision_for(10, 10) == "accept"
    assert rules.decision_for(10, 4) == "partial"
    assert rules.decision_for(10, 0) == "reject"
    assert rules.decision_for(None, 3) == "pending"
