"""Connector to the existing RMS (the inventory system of record).

Qi never keeps the official stock. After a Goods Received Note is confirmed, its accepted lines are put in the
rms_outbox table in the same transaction, then sent here. The GRN number is the idempotency key, so a retry after a
lost reply cannot post twice if the RMS honours it.

Modes (QI_RMS_MODE):
  stub - writes to data/rms_stub_ledger.json only. Clearly a test stand-in; nothing leaves this machine.
  http - POST {QI_RMS_URL}/goods-receipts with Authorization: Bearer QI_RMS_TOKEN and Idempotency-Key: <GRN no>.
         The exact RMS API is not known yet; adjust payload() when it is.
"""
from __future__ import annotations

import json
import threading
import urllib.request

from .config import settings
from .db import dumps, now, tx

_LOCK = threading.Lock()
STUB = settings.data_dir / "rms_stub_ledger.json"


def payload(grn: dict) -> dict:
    return {
        "external_reference": grn["grn_no"], "source": "qi-vendor-validation", "vendor": grn["vendor"],
        "receipt_reference": grn.get("receipt_ref"), "received_at": grn["confirmed_at"],
        "lines": [{"product": l["product_key"], "rms_product_id": l.get("rms_id"), "quantity": l["accepted"],
                   "unit": l["unit"], "unit_price": l.get("unit_price")} for l in grn["lines"] if l["accepted"] > 0],
    }


def _send(body: dict) -> dict:
    if settings.rms_mode == "http":
        req = urllib.request.Request(
            settings.rms_url.rstrip("/") + "/goods-receipts", data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {settings.rms_token}",
                     "Idempotency-Key": body["external_reference"]})
        with urllib.request.urlopen(req, timeout=20) as r:
            return {"status": r.status, "body": r.read(2000).decode("utf-8", "replace")}
    with _LOCK:
        ledger = json.loads(STUB.read_text(encoding="utf-8")) if STUB.exists() else []
        if not any(e["external_reference"] == body["external_reference"] for e in ledger):
            ledger.append({**body, "stub_received_at": now()})
            STUB.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"status": 200, "body": "recorded in the local RMS stub (test only)"}


def flush(grn_no: str | None = None) -> list[dict]:
    """Send pending outbox entries (one GRN, or all pending/failed)."""
    from .db import db
    with db() as c:
        q = "SELECT * FROM rms_outbox WHERE status != 'sent'" + (" AND grn_no = ?" if grn_no else "")
        items = [dict(r) for r in c.execute(q, (grn_no,) if grn_no else ())]
    results = []
    for item in items:
        try:
            res = _send(json.loads(item["payload"]))
            status = "sent" if 200 <= res["status"] < 300 else "failed"
        except Exception as exc:  # noqa: BLE001
            res, status = {"error": f"{type(exc).__name__}: {exc}"}, "failed"
        with tx() as c:
            c.execute("UPDATE rms_outbox SET status=?, attempts=attempts+1, response=?, updated=? WHERE id=?",
                      (status, dumps(res), now(), item["id"]))
        # res carries the HTTP code as "status"; keep it as http_status so "sent"/"failed" is not overwritten
        results.append({"grn_no": item["grn_no"], **{("http_status" if k == "status" else k): v for k, v in res.items()},
                        "status": status})
    return results
