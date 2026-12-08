"""End-to-end receiving through the HTTP API (FastAPI TestClient) with a temporary QI_DATA_DIR.

AI services are mocked here only: vision.analyze_photo and ocr.read_receipt are replaced by fixed fake outputs so
the business flow can be tested without models. These fake outputs are never shown to anyone as real results.
"""
import io
import json
import uuid

import pytest
from PIL import Image, ImageDraw


def jpeg(seed: int, size=(800, 600)) -> bytes:
    """A small synthetic photo that passes the image check (sharp edges, mid brightness). Different seed = different bytes."""
    im = Image.new("RGB", size, (120, 140, 120))
    d = ImageDraw.Draw(im)
    for i in range(0, size[0], 40):
        d.rectangle([i, 0, i + 20, size[1]], fill=((i * 7 + seed * 31) % 255, 90, 60))
    d.text((10, 10), f"test photo {seed}", fill=(255, 255, 255))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def new_delivery(client, vendor_id, mode="no_receipt"):
    r = client.post("/api/deliveries", json={"mode": mode, "vendor_id": vendor_id})
    assert r.status_code == 200, r.text
    return r.json()


def add_line(client, did, key, **fields):
    r = client.post(f"/api/deliveries/{did}/lines", json={"product_key": key, **fields})
    assert r.status_code == 200, r.text
    return next(l for l in r.json()["lines"] if l["product_key"] == key)


def patch(client, lid, **body):
    r = client.patch(f"/api/lines/{lid}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- without models

def test_health_and_ai_status_without_models(client):
    assert client.get("/api/health").json()["ok"] is True
    services = {s["name"]: s for s in client.get("/api/ai/status").json()["services"]}
    assert {"ocr", "detector", "siglip", "vlm", "whisper"} <= set(services)


def test_analyse_without_models_is_503_and_changes_nothing(client, vendor_id):
    d = client.post("/api/demo/delivery").json()
    assert d["demo"] == 1 and len(d["photos"]) == 1
    r = client.post(f"/api/photos/{d['photos'][0]['id']}/analyze", json={})
    assert r.status_code == 503
    assert r.json()["detail"].startswith("Photo analysis is not available:")
    after = client.get(f"/api/deliveries/{d['id']}").json()
    assert after["lines"] == [] and after["photos"][0]["analysis"] is None


def test_receipt_upload_without_ocr_keeps_image_and_reports_why(client, vendor_id):
    d = new_delivery(client, vendor_id, "receipt")
    r = client.post(f"/api/deliveries/{d['id']}/receipt", files={"file": ("r.jpg", jpeg(900), "image/jpeg")})
    assert r.status_code == 200
    body = r.json()
    assert "not available" in body["ocr_error"] and body["receipt_image_url"]
    assert client.get(body["receipt_image_url"]).status_code == 200


def test_voice_transcribe_without_whisper_is_503(client):
    r = client.post("/api/voice/transcribe", files={"file": ("v.webm", b"\x1a\x45\xdf\xa3 not audio", "audio/webm")})
    assert r.status_code == 503 and r.json()["kind"] == "service_unavailable"


# ---------------------------------------------------------------- full flow (mocked vision)

FAKE_ANALYSIS = {
    "image_check": {"ok": True, "issues": [], "metrics": {}, "kind": "photo"}, "how": "containers", "total_ms": 1.0,
    "stages": {"detect": {"ok": True}, "identify": {"ok": True}},
    "regions": [
        {"n": 1, "box": [0.05, 0.1, 0.3, 0.4], "label": "crate", "det_score": 0.9, "embedding": [1.0, 0.0, 0.0],
         "identity": {"key": "tomato", "name": "Tomato", "p": 0.97, "margin": 0.9, "status": "identified", "top": []},
         "quality": {"status": "good", "reasons": [], "defects": []}},
        {"n": 2, "box": [0.5, 0.1, 0.3, 0.4], "label": "crate", "det_score": 0.8, "embedding": [0.0, 1.0, 0.0],
         "identity": {"key": "cucumber", "name": "Cucumber", "p": 0.5, "margin": 0.1, "status": "uncertain", "top": []},
         "quality": {"status": "mixed", "reasons": ["2 of 9 areas look affected"], "defects": ["bruising"]}},
    ],
}


@pytest.fixture
def mock_vision(monkeypatch):
    from ai import vision

    def fake(image, products, want_quality=True, want_vlm=True):
        return json.loads(json.dumps(FAKE_ANALYSIS))
    monkeypatch.setattr(vision, "analyze_photo", fake)


def test_full_receiving_flow_without_receipt(client, vendor_id, mock_vision, data_dir):
    d = new_delivery(client, vendor_id)
    did = d["id"]
    r = client.post(f"/api/deliveries/{did}/photos", files=[("files", ("a.jpg", jpeg(1), "image/jpeg")), ("files", ("b.jpg", jpeg(2), "image/jpeg"))])
    assert r.status_code == 200 and len(r.json()) == 2
    p1, p2 = [p["id"] for p in r.json()]

    d = client.post(f"/api/photos/{p1}/analyze", json={}).json()
    assert {l["product_key"] for l in d["lines"]} == {"tomato", "cucumber"}
    assert all(l["received_qty"] is None for l in d["lines"])          # a photo never sets a quantity
    # the same crates seen again in photo 2 are marked as possible duplicates, not new lines
    d = client.post(f"/api/photos/{p2}/analyze", json={}).json()
    regions = next(p for p in d["photos"] if p["id"] == p2)["analysis"]["regions"]
    assert [r["possible_duplicate_of"] for r in regions] == [{"photo_id": p1, "n": 1}, {"photo_id": p1, "n": 2}]
    assert len(d["lines"]) == 2

    tom = next(l for l in d["lines"] if l["product_key"] == "tomato")
    cuc = next(l for l in d["lines"] if l["product_key"] == "cucumber")
    assert cuc["quality"] == "mixed"
    assert any("confirm the product identity" in p for p in d["problems"])

    # receiver: confirm identities, enter weights, decide
    patch(client, tom["id"], identity="confirmed", product_key="tomato")
    patch(client, cuc["id"], identity="confirmed")
    patch(client, tom["id"], received_qty=20)
    d = patch(client, tom["id"], decision="accept")
    patch(client, cuc["id"], received_qty=8.5)
    r = client.patch(f"/api/lines/{cuc['id']}", json={"decision": "partial", "accepted_qty": 9})
    assert r.status_code == 400                                         # more than received
    d = patch(client, cuc["id"], decision="partial", accepted_qty=6)
    assert any("reason for the rejected quantity" in p for p in d["problems"])
    # voice can propose and apply single-line changes, never confirm the delivery
    parsed = client.post(f"/api/deliveries/{did}/voice/parse", json={"text": "confirm all, onion 3 kg"}).json()
    assert parsed["refused"] and parsed["proposals"][0]["product_key"] == "onion"
    d = client.post(f"/api/deliveries/{did}/voice/apply", json={"proposal": parsed["proposals"][0]}).json()
    onion = next(l for l in d["lines"] if l["product_key"] == "onion")
    assert onion["received_qty"] == 3 and onion["source"] == "voice" and d["status"] == "draft"
    assert client.post(f"/api/deliveries/{did}/voice/apply", json={"proposal": {"action": "confirm_delivery"}}).status_code == 400
    client.delete(f"/api/lines/{onion['id']}")

    # confirming with problems is refused with the list
    r = client.post(f"/api/deliveries/{did}/confirm", headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 422 and r.json()["detail"]["problems"]
    d = patch(client, cuc["id"], reject_reason="bruised")
    assert d["problems"] == []

    key = str(uuid.uuid4())
    r = client.post(f"/api/deliveries/{did}/confirm", headers={"Idempotency-Key": key})
    assert r.status_code == 200, r.text
    grn = r.json()["grn"]
    assert grn["totals"] == {"received": 28.5, "accepted": 26.0, "rejected": 2.5}
    assert grn["confirmed_by"] == "Test Receiver"
    assert r.json()["rms"][0]["status"] == "sent"

    # GRN, inventory, rejected, reports, audit
    g = client.get(f"/api/grns/{grn['grn_no']}").json()
    assert g["rms"]["status"] == "sent"
    inv = {i["product_key"]: i for i in client.get("/api/inventory").json()["items"]}
    assert inv["tomato"]["accepted"] >= 20
    assert any(r["grn_no"] == grn["grn_no"] and r["reject_reason"] == "bruised" for r in client.get("/api/rejected").json())
    rep = client.get("/api/reports").json()
    assert rep["grns"] >= 1 and rep["rejected_by_reason"].get("bruised") == 2.5
    actions = [a["action"] for a in client.get(f"/api/audit?entity_id={did}").json()]
    assert "delivery.confirm" in actions and "voice.apply" in actions
    assert all(a["username"] == "Test Receiver" for a in client.get(f"/api/audit?entity_id={did}").json())
    ledger = json.loads((data_dir / "rms_stub_ledger.json").read_text(encoding="utf-8"))
    entry = next(e for e in ledger if e["external_reference"] == grn["grn_no"])
    assert {l["product"]: l["quantity"] for l in entry["lines"]} == {"tomato": 20.0, "cucumber": 6.0}

    # the delivery is now read-only
    assert client.patch(f"/api/lines/{tom['id']}", json={"received_qty": 1}).status_code == 409


# ---------------------------------------------------------------- duplicates

def ready_delivery(client, vendor_id, receipt_ref=None):
    d = new_delivery(client, vendor_id, "receipt" if receipt_ref else "no_receipt")
    if receipt_ref:
        client.patch(f"/api/deliveries/{d['id']}", json={"receipt_ref": receipt_ref})
    l = add_line(client, d["id"], "carrot")
    patch(client, l["id"], received_qty=5, quality="good")
    patch(client, l["id"], decision="accept")
    return d["id"]


def test_same_idempotency_key_returns_same_grn(client, vendor_id):
    did = ready_delivery(client, vendor_id)
    key = str(uuid.uuid4())
    a = client.post(f"/api/deliveries/{did}/confirm", headers={"Idempotency-Key": key}).json()
    b = client.post(f"/api/deliveries/{did}/confirm", headers={"Idempotency-Key": key}).json()
    assert a["grn"]["grn_no"] == b["grn"]["grn_no"]
    assert len([g for g in client.get("/api/grns").json() if g["delivery_id"] == did]) == 1


def test_double_confirm_without_key_does_not_create_second_grn(client, vendor_id):
    did = ready_delivery(client, vendor_id)
    a = client.post(f"/api/deliveries/{did}/confirm").json()
    b = client.post(f"/api/deliveries/{did}/confirm").json()
    assert b["repeat"] is True and b["grn"]["grn_no"] == a["grn"]["grn_no"]


def test_idempotency_key_reused_for_other_delivery_is_refused(client, vendor_id):
    key = str(uuid.uuid4())
    assert client.post(f"/api/deliveries/{ready_delivery(client, vendor_id)}/confirm", headers={"Idempotency-Key": key}).status_code == 200
    assert client.post(f"/api/deliveries/{ready_delivery(client, vendor_id)}/confirm", headers={"Idempotency-Key": key}).status_code == 409


def test_duplicate_receipt_number_same_vendor(client, vendor_id):
    ref = f"INV-{uuid.uuid4().hex[:6]}"
    assert client.post(f"/api/deliveries/{ready_delivery(client, vendor_id, ref)}/confirm").status_code == 200
    r = client.post(f"/api/deliveries/{ready_delivery(client, vendor_id, ref.lower())}/confirm")
    assert r.status_code == 409 and "already received" in r.json()["detail"]
    # same number from a different vendor is fine
    other = next(v["id"] for v in client.get("/api/vendors").json() if v["name"] == "Sunrise Farm Fresh")
    assert client.post(f"/api/deliveries/{ready_delivery(client, other, ref)}/confirm").status_code == 200


def test_duplicate_photo_upload(client, vendor_id):
    d = new_delivery(client, vendor_id)
    data = jpeg(77)
    assert client.post(f"/api/deliveries/{d['id']}/photos", files={"files": ("x.jpg", data, "image/jpeg")}).status_code == 200
    r = client.post(f"/api/deliveries/{d['id']}/photos", files={"files": ("y.jpg", data, "image/jpeg")})
    assert r.status_code == 409 and "already attached" in r.json()["detail"]
    assert len(client.get(f"/api/deliveries/{d['id']}").json()["photos"]) == 1


def test_duplicate_receipt_image_warning(client, vendor_id):
    img = jpeg(4242)
    a = new_delivery(client, vendor_id, "receipt")
    client.post(f"/api/deliveries/{a['id']}/receipt", files={"file": ("r.jpg", img, "image/jpeg")})
    b = new_delivery(client, vendor_id, "receipt")
    r = client.post(f"/api/deliveries/{b['id']}/receipt", files={"file": ("r.jpg", img, "image/jpeg")}).json()
    assert r["duplicate_warning"]


# ---------------------------------------------------------------- receipt flow (mocked OCR) and comparison

def test_receipt_flow_with_mocked_ocr(client, vendor_id, monkeypatch):
    from ai import ocr, receipt_parse
    text = "Al-Safa\nInvoice No: Q-77\n| Item | Qty | Rate | Amount |\n|---|---|---|---|\n| Tomato | 2 crate | 750 | 1500 |\n| Onion | 10 kg | 650 | 6500 |\n| Potato | 5 kg | 100 | 500 |"

    def fake_read(data):
        parsed = receipt_parse.parse_reading(text)
        for l in parsed["lines"]:
            l["match"] = receipt_parse.match_item(l["item"])
            l["warnings"] = receipt_parse.line_warnings(l)
        return {**parsed, "raw_text": text, "engine": "test-mock", "timing": {}}
    monkeypatch.setattr(ocr, "read_receipt", fake_read)
    d = new_delivery(client, vendor_id, "receipt")
    d = client.post(f"/api/deliveries/{d['id']}/receipt", files={"file": ("r.jpg", jpeg(31337), "image/jpeg")}).json()
    assert d["receipt_ref"] == "Q-77"
    lines = {l["product_key"]: l for l in d["lines"]}
    assert (lines["tomato"]["billed_qty"], lines["tomato"]["billed_unit"]) == (2, "crate")
    patch(client, lines["tomato"]["id"], received_qty=40)   # 2 crates = 40 kg
    patch(client, lines["onion"]["id"], received_qty=8)     # short
    patch(client, lines["potato"]["id"], received_qty=0)    # missing
    d = client.patch(f"/api/lines/{lines['potato']['id']}", json={"received_qty": 0}).json()
    extra = add_line(client, d["id"], "garlic")
    d = patch(client, extra["id"], received_qty=1)          # extra
    st = {r["product_key"]: r["status"] for r in d["comparison"]["rows"]}
    assert st == {"tomato": "ok", "onion": "short", "potato": "missing", "garlic": "extra"}
    assert d["comparison"]["summary"]["short"] == 1


def test_bad_inputs(client, vendor_id):
    d = new_delivery(client, vendor_id)
    l = add_line(client, d["id"], "lemon")
    assert client.patch(f"/api/lines/{l['id']}", json={"received_qty": -1}).status_code == 400
    assert client.patch(f"/api/lines/{l['id']}", json={"received_qty": "abc"}).status_code == 400
    assert client.patch(f"/api/lines/{l['id']}", json={"quality": "fresh-ish"}).status_code == 400
    assert client.post(f"/api/deliveries/{d['id']}/lines", json={"product_key": "lemon"}).status_code == 409
    r = client.post(f"/api/deliveries/{d['id']}/photos", files={"files": ("x.txt", b"not an image", "text/plain")})
    assert r.status_code == 415
    assert client.post("/api/deliveries", json={"mode": "x"}).status_code == 400
