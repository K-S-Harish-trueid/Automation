"""Inventory Management System powered by Qi — vendor supply validation API.

Run:  python -m uvicorn qi.main:app --app-dir backend --host 127.0.0.1 --port 8800
Login is switched off for now (user request, 8 Dec 2026): the person's name is sent in the X-Qi-User header and
written to the audit log. Do not expose this server beyond the local network until authentication is added.
"""
from __future__ import annotations

import hashlib
import io
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import Body, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError

from ai import receipt_parse
from ai.runtime import QueueFull, QueueTimeout, ServiceDisabled, runtime

from . import rms, rules, voice_commands
from .config import APP_ROOT, settings
from .db import audit, db, dumps, loads, migrate, now, row, rows, tx
from .seed import seed

Image.MAX_IMAGE_PIXELS = 40_000_000
app = FastAPI(title="Inventory Management System powered by Qi", version="0.1.0")
UPLOADS = settings.data_dir / "uploads"
SAMPLES = APP_ROOT / "samples"
QUALITY_RANK = ["good", "not_checked", "image_insufficient", "uncertain", "mixed", "damaged", "rotten"]


# ---------------------------------------------------------------- startup, errors

@app.on_event("startup")
def _startup() -> None:
    migrate()
    with tx() as c:
        seed(c)
    _sync_catalog()
    # load AI services lazily: importing registers them, nothing is loaded yet
    from ai import ocr, vision, voice  # noqa: F401

    def store(run):
        with db() as c:
            c.execute("INSERT INTO ai_runs (ts, service, model, device, ok, queue_ms, load_ms, infer_ms, vram_mb, rss_mb, error)"
                      " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (datetime.fromtimestamp(run.ts, timezone.utc).isoformat(timespec="seconds"), run.service,
                       runtime.specs[run.service].model, run.device, int(run.ok), run.queue_ms, run.load_ms, run.infer_ms,
                       run.accel_mb, run.rss_mb, run.error or None))
    runtime.on_run = store
    with db() as c:
        for r in c.execute("SELECT key, value FROM settings_kv WHERE key LIKE 'ai.enabled.%'"):
            name = r["key"].split(".", 2)[2]
            if name in runtime.specs and r["value"] == "0":
                runtime.disabled.add(name)


@app.exception_handler(ServiceDisabled)
def _disabled(_, exc):
    return JSONResponse({"detail": str(exc), "kind": "service_unavailable"}, status_code=503)


@app.exception_handler(QueueFull)
def _full(_, exc):
    return JSONResponse({"detail": str(exc), "kind": "busy"}, status_code=429)


@app.exception_handler(QueueTimeout)
def _timeout(_, exc):
    return JSONResponse({"detail": str(exc), "kind": "busy"}, status_code=503)


def who(user: str | None) -> str:
    return (user or "receiver").strip()[:60] or "receiver"


# ---------------------------------------------------------------- catalogue helpers

def products(c) -> dict[str, dict]:
    out = {}
    for r in c.execute("SELECT * FROM products WHERE active = 1 ORDER BY name"):
        d = dict(r)
        d["aliases"] = loads(d["aliases"], [])
        d["conversions"] = loads(d["conversions"], {})
        d["plural"] = d["aliases"][0] if d["aliases"] else d["name"].lower()
        out[d["key"]] = d
    return out


def _sync_catalog() -> None:
    with db() as c:
        receipt_parse.set_catalog({k: [p["name"], k, *p["aliases"]] for k, p in products(c).items()}, restrict=True)


def vision_products(c) -> list[dict]:
    return [{"key": k, "name": p["name"], "plural": p["plural"]} for k, p in products(c).items()]


# ---------------------------------------------------------------- delivery helpers

def _line(d: dict) -> dict:
    d = dict(d)
    d["evidence"] = loads(d.get("evidence"), [])
    d["quality_detail"] = loads(d.get("quality_detail"), None)
    return d


def _photo(d: dict, full: bool = False) -> dict:
    d = dict(d)
    d["image_check"] = loads(d.get("image_check"), None)
    a = loads(d.get("analysis"), None)
    if a and not full:
        for r in a.get("regions", []):
            r.pop("embedding", None)
    d["analysis"] = a
    d["url"] = f"/api/photos/{d['id']}/image"
    d.pop("path", None)
    return d


def get_delivery(c, did: str) -> dict:
    d = row(c.execute("SELECT d.*, v.name AS vendor_name FROM deliveries d LEFT JOIN vendors v ON v.id = d.vendor_id"
                      " WHERE d.id = ?", (did,)).fetchone())
    if not d:
        raise HTTPException(404, "Delivery not found.")
    return d


def full_delivery(c, did: str) -> dict:
    d = get_delivery(c, did)
    prods = products(c)
    lines = [_line(r) for r in rows(c.execute("SELECT * FROM lines WHERE delivery_id = ? ORDER BY position, id", (did,)))]
    d["receipt"] = loads(d.pop("receipt_json"), None)
    if d["receipt"]:
        d["receipt"].pop("raw_text_full", None)
    d["lines"] = lines
    d["photos"] = [_photo(r) for r in rows(c.execute("SELECT * FROM photos WHERE delivery_id = ? AND kind = 'goods' ORDER BY id", (did,)))]
    d["receipt_image_url"] = f"/api/deliveries/{did}/receipt-image" if d.get("receipt_image") else None
    d.pop("receipt_image", None)
    d["comparison"] = rules.compare(lines, prods, d["mode"] == "receipt")
    d["receipt_checks"] = rules.receipt_arithmetic(d["receipt"])
    d["problems"] = rules.confirm_problems(d, lines, prods) if d["status"] == "draft" else []
    if d.get("grn_no"):
        g = row(c.execute("SELECT payload FROM grns WHERE grn_no = ?", (d["grn_no"],)).fetchone())
        d["grn"] = loads(g["payload"]) if g else None
    return d


def require_draft(d: dict) -> None:
    if d["status"] != "draft":
        raise HTTPException(409, f"This delivery is {d['status']} and can no longer be changed.")


def next_position(c, did: str) -> int:
    return (c.execute("SELECT COALESCE(MAX(position), 0) FROM lines WHERE delivery_id = ?", (did,)).fetchone()[0] or 0) + 1


# ---------------------------------------------------------------- safe uploads

async def read_upload(f: UploadFile, kinds=("JPEG", "PNG", "WEBP")) -> tuple[bytes, Image.Image, str]:
    limit = int(settings.max_upload_mb * 2**20)
    data = await f.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File is larger than {settings.max_upload_mb:g} MB.")
    if not data:
        raise HTTPException(400, "The file is empty.")
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format
            if fmt not in kinds:
                raise HTTPException(415, "Use a JPEG, PNG or WEBP image.")
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            image = ImageOps.exif_transpose(im).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(415, "This file is not a readable image.") from exc
    return data, image, fmt.lower().replace("jpeg", "jpg")


def store_file(data: bytes, ext: str) -> tuple[str, str]:
    sha = hashlib.sha256(data).hexdigest()
    path = UPLOADS / f"{sha}.{ext}"
    if not path.exists():
        path.write_bytes(data)
    return str(path.relative_to(settings.data_dir)), sha


def _file(rel: str) -> Path:
    path = (settings.data_dir / rel).resolve()
    if settings.data_dir.resolve() not in path.parents:
        raise HTTPException(404)
    return path


# ---------------------------------------------------------------- health & overview

@app.get("/api/health")
def health():
    return {"ok": True, "time": now(), "rms_mode": settings.rms_mode, "demo_data": settings.demo_data}


@app.get("/api/overview")
def overview():
    today = date.today().isoformat()
    with db() as c:
        counts = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM deliveries GROUP BY status")}
        todays = rows(c.execute("SELECT payload FROM grns WHERE substr(created,1,10) = ?", (today,)))
        recent = rows(c.execute("SELECT d.id, d.mode, d.status, d.receipt_ref, d.grn_no, d.created, d.updated, d.demo,"
                                " v.name vendor_name, (SELECT COUNT(*) FROM lines l WHERE l.delivery_id = d.id) n_lines"
                                " FROM deliveries d LEFT JOIN vendors v ON v.id = d.vendor_id"
                                " WHERE d.status != 'cancelled' ORDER BY d.updated DESC LIMIT 8"))
        issues = c.execute("SELECT COUNT(*) FROM lines l JOIN deliveries d ON d.id = l.delivery_id WHERE d.status='draft'"
                           " AND l.quality IN ('damaged','rotten','mixed','uncertain','image_insufficient')").fetchone()[0]
        outbox = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM rms_outbox GROUP BY status")}
    acc = rej = 0.0
    for g in todays:
        p = loads(g["payload"], {})
        acc += sum(l["accepted"] for l in p.get("lines", []))
        rej += sum(l["rejected"] for l in p.get("lines", []))
    return {"drafts": counts.get("draft", 0), "confirmed": counts.get("confirmed", 0), "today_grns": len(todays),
            "today_accepted_kg": round(acc, 2), "today_rejected_kg": round(rej, 2), "open_quality_issues": issues,
            "rms_outbox": outbox, "recent": recent, "ai": runtime.status()}


# ---------------------------------------------------------------- vendors & products

@app.get("/api/vendors")
def list_vendors():
    with db() as c:
        return rows(c.execute("SELECT v.*, (SELECT COUNT(*) FROM deliveries d WHERE d.vendor_id = v.id AND d.status='confirmed')"
                              " AS deliveries FROM vendors v ORDER BY v.active DESC, v.name"))


@app.post("/api/vendors")
def add_vendor(body: dict = Body(...), x_qi_user: str | None = Header(None)):
    name = str(body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Vendor name is required.")
    with tx() as c:
        if c.execute("SELECT 1 FROM vendors WHERE name = ?", (name,)).fetchone():
            raise HTTPException(409, "A vendor with this name already exists.")
        cur = c.execute("INSERT INTO vendors (name, code, phone, notes, rms_id, created) VALUES (?,?,?,?,?,?)",
                        (name, body.get("code"), body.get("phone"), body.get("notes"), body.get("rms_id"), now()))
        audit(c, who(x_qi_user), "vendor.create", "vendor", cur.lastrowid, {"name": name})
        return row(c.execute("SELECT * FROM vendors WHERE id = ?", (cur.lastrowid,)).fetchone())


@app.patch("/api/vendors/{vid}")
def edit_vendor(vid: int, body: dict = Body(...), x_qi_user: str | None = Header(None)):
    fields = {k: body[k] for k in ("name", "code", "phone", "notes", "rms_id", "active") if k in body}
    if not fields:
        raise HTTPException(400, "Nothing to change.")
    with tx() as c:
        c.execute(f"UPDATE vendors SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?", (*fields.values(), vid))
        audit(c, who(x_qi_user), "vendor.update", "vendor", vid, fields)
        return row(c.execute("SELECT * FROM vendors WHERE id = ?", (vid,)).fetchone())


@app.get("/api/products")
def list_products():
    with db() as c:
        out = []
        for r in c.execute("SELECT * FROM products ORDER BY active DESC, name"):
            d = dict(r)
            d["aliases"], d["conversions"] = loads(d["aliases"], []), loads(d["conversions"], {})
            out.append(d)
        return out


@app.post("/api/products")
def add_product(body: dict = Body(...), x_qi_user: str | None = Header(None)):
    name = str(body.get("name") or "").strip()
    key = str(body.get("key") or name).strip().lower()
    if not name:
        raise HTTPException(400, "Product name is required.")
    with tx() as c:
        if c.execute("SELECT 1 FROM products WHERE key = ?", (key,)).fetchone():
            raise HTTPException(409, "This product already exists.")
        c.execute("INSERT INTO products (key, name, unit, aliases, conversions, ref_price, rms_id) VALUES (?,?,?,?,?,?,?)",
                  (key, name, body.get("unit") or "kg", dumps(body.get("aliases") or [name.lower()]),
                   dumps(body.get("conversions") or {}), body.get("ref_price"), body.get("rms_id")))
        audit(c, who(x_qi_user), "product.create", "product", key, {"name": name})
    _sync_catalog()
    return {"key": key}


@app.patch("/api/products/{key}")
def edit_product(key: str, body: dict = Body(...), x_qi_user: str | None = Header(None)):
    fields = {}
    for k in ("name", "unit", "ref_price", "rms_id", "active", "category"):
        if k in body:
            fields[k] = body[k]
    for k in ("aliases", "conversions"):
        if k in body:
            fields[k] = dumps(body[k])
    if not fields:
        raise HTTPException(400, "Nothing to change.")
    with tx() as c:
        c.execute(f"UPDATE products SET {', '.join(f'{k} = ?' for k in fields)} WHERE key = ?", (*fields.values(), key))
        audit(c, who(x_qi_user), "product.update", "product", key, body)
    _sync_catalog()
    return {"key": key}


# ---------------------------------------------------------------- deliveries

@app.get("/api/deliveries")
def list_deliveries(status: str | None = None, vendor_id: int | None = None, q: str | None = None, limit: int = 100):
    sql = ("SELECT d.id, d.mode, d.status, d.receipt_ref, d.receipt_date, d.grn_no, d.created, d.updated, d.confirmed_at,"
           " d.created_by, d.confirmed_by, d.demo, v.name vendor_name, d.vendor_id,"
           " (SELECT COUNT(*) FROM lines l WHERE l.delivery_id = d.id) n_lines,"
           " (SELECT COALESCE(SUM(accepted_qty),0) FROM lines l WHERE l.delivery_id = d.id) accepted,"
           " (SELECT COALESCE(SUM(rejected_qty),0) FROM lines l WHERE l.delivery_id = d.id) rejected"
           " FROM deliveries d LEFT JOIN vendors v ON v.id = d.vendor_id WHERE 1=1")
    args: list = []
    if status:
        sql += " AND d.status = ?"
        args.append(status)
    if vendor_id:
        sql += " AND d.vendor_id = ?"
        args.append(vendor_id)
    if q:
        sql += " AND (d.receipt_ref LIKE ? OR d.grn_no LIKE ? OR v.name LIKE ?)"
        args += [f"%{q}%"] * 3
    sql += " ORDER BY d.updated DESC LIMIT ?"
    args.append(min(max(limit, 1), 500))
    with db() as c:
        return rows(c.execute(sql, args))


@app.post("/api/deliveries")
def create_delivery(body: dict = Body(...), x_qi_user: str | None = Header(None)):
    mode = body.get("mode")
    if mode not in ("no_receipt", "receipt"):
        raise HTTPException(400, "mode must be 'no_receipt' or 'receipt'.")
    did = uuid.uuid4().hex[:12]
    with tx() as c:
        vid = body.get("vendor_id")
        if vid and not c.execute("SELECT 1 FROM vendors WHERE id = ?", (vid,)).fetchone():
            raise HTTPException(400, "Unknown vendor.")
        c.execute("INSERT INTO deliveries (id, mode, vendor_id, created_by, created, updated) VALUES (?,?,?,?,?,?)",
                  (did, mode, vid, who(x_qi_user), now(), now()))
        audit(c, who(x_qi_user), "delivery.create", "delivery", did, {"mode": mode, "vendor_id": vid})
    with db() as c:
        return full_delivery(c, did)


@app.get("/api/deliveries/{did}")
def read_delivery(did: str):
    with db() as c:
        return full_delivery(c, did)


@app.patch("/api/deliveries/{did}")
def edit_delivery(did: str, body: dict = Body(...), x_qi_user: str | None = Header(None)):
    fields = {k: body[k] for k in ("vendor_id", "receipt_ref", "receipt_date", "receipt_total", "receipt_currency", "notes", "mode")
              if k in body}
    if "mode" in fields and fields["mode"] not in ("no_receipt", "receipt"):
        raise HTTPException(400, "Invalid mode.")
    with tx() as c:
        require_draft(get_delivery(c, did))
        if fields:
            c.execute(f"UPDATE deliveries SET {', '.join(f'{k} = ?' for k in fields)}, updated = ? WHERE id = ?",
                      (*fields.values(), now(), did))
            audit(c, who(x_qi_user), "delivery.update", "delivery", did, fields)
    with db() as c:
        return full_delivery(c, did)


@app.post("/api/deliveries/{did}/cancel")
def cancel_delivery(did: str, x_qi_user: str | None = Header(None)):
    with tx() as c:
        require_draft(get_delivery(c, did))
        c.execute("UPDATE deliveries SET status = 'cancelled', updated = ? WHERE id = ?", (now(), did))
        audit(c, who(x_qi_user), "delivery.cancel", "delivery", did)
    return {"ok": True}


# ---------------------------------------------------------------- goods photos and AI analysis

@app.post("/api/deliveries/{did}/photos")
async def add_photos(did: str, files: list[UploadFile] = File(...), x_qi_user: str | None = Header(None)):
    from ai import image_check
    out = []
    for f in files[:10]:
        data, image, ext = await read_upload(f)
        rel, sha = store_file(data, ext)
        check = image_check.check(image, "photo")
        with tx() as c:
            require_draft(get_delivery(c, did))
            if c.execute("SELECT 1 FROM photos WHERE delivery_id = ? AND sha256 = ?", (did, sha)).fetchone():
                raise HTTPException(409, f"{f.filename}: this exact photo is already attached to the delivery.")
            cur = c.execute("INSERT INTO photos (delivery_id, kind, path, sha256, width, height, image_check, created)"
                            " VALUES (?,?,?,?,?,?,?,?)", (did, "goods", rel, sha, image.width, image.height, dumps(check), now()))
            c.execute("UPDATE deliveries SET updated = ? WHERE id = ?", (now(), did))
            audit(c, who(x_qi_user), "photo.add", "delivery", did, {"photo": cur.lastrowid, "sha256": sha[:16]})
            out.append(_photo(row(c.execute("SELECT * FROM photos WHERE id = ?", (cur.lastrowid,)).fetchone())))
    return out


@app.get("/api/photos/{pid}/image")
def photo_image(pid: int):
    with db() as c:
        p = row(c.execute("SELECT path FROM photos WHERE id = ?", (pid,)).fetchone())
    if not p:
        raise HTTPException(404)
    return FileResponse(_file(p["path"]), headers={"Cache-Control": "private, max-age=86400"})


@app.delete("/api/photos/{pid}")
def delete_photo(pid: int, x_qi_user: str | None = Header(None)):
    with tx() as c:
        p = row(c.execute("SELECT * FROM photos WHERE id = ?", (pid,)).fetchone())
        if not p:
            raise HTTPException(404)
        require_draft(get_delivery(c, p["delivery_id"]))
        for l in rows(c.execute("SELECT id, evidence FROM lines WHERE delivery_id = ?", (p["delivery_id"],))):
            ev = [e for e in loads(l["evidence"], []) if e.get("photo_id") != pid]
            c.execute("UPDATE lines SET evidence = ? WHERE id = ?", (dumps(ev), l["id"]))
        c.execute("DELETE FROM photos WHERE id = ?", (pid,))
        audit(c, who(x_qi_user), "photo.delete", "delivery", p["delivery_id"], {"photo": pid})
    return {"ok": True}


DUPLICATE_SIM = 0.93   # SigLIP2 crop similarity above which a crate in another photo is "possibly the same crate"


@app.post("/api/photos/{pid}/analyze")
def analyze(pid: int, body: dict = Body(default={}), x_qi_user: str | None = Header(None)):
    """Detection + identification + quality on one goods photo, then propose delivery lines.
    A detection never sets a quantity. A crate that looks like one already seen in another photo of this delivery
    is marked as a possible duplicate and not counted until the receiver decides."""
    from ai import vision
    with db() as c:
        p = row(c.execute("SELECT * FROM photos WHERE id = ?", (pid,)).fetchone())
        if not p:
            raise HTTPException(404)
        require_draft(get_delivery(c, p["delivery_id"]))
        prods = vision_products(c)
        others = [(o["id"], loads(o["analysis"], {})) for o in rows(c.execute(
            "SELECT id, analysis FROM photos WHERE delivery_id = ? AND id != ? AND analysis IS NOT NULL", (p["delivery_id"], pid)))]
    with Image.open(_file(p["path"])) as im:
        image = ImageOps.exif_transpose(im).convert("RGB")
    result = vision.analyze_photo(image, prods, want_quality=body.get("quality", True), want_vlm=body.get("vlm", True))
    did = p["delivery_id"]
    st = result["stages"]
    if not st.get("detect", {}).get("ok") and not st.get("identify", {}).get("ok"):
        # Nothing was detected or identified (models missing or switched off). Do not store a whole-photo
        # "Unidentified item" as if it were a finding: answer 503 with the reasons and change nothing.
        reasons = "; ".join(v["error"] for v in st.values() if v.get("error"))
        raise ServiceDisabled(f"Photo analysis is not available: {reasons}")
    for r in result["regions"]:
        best = (0.0, None)
        for oid, oa in others:
            for orr in (oa or {}).get("regions", []):
                if orr.get("identity") and r.get("identity") and orr["identity"].get("key") == r["identity"].get("key"):
                    s = vision.similarity(r.get("embedding"), orr.get("embedding"))
                    if s > best[0]:
                        best = (s, {"photo_id": oid, "n": orr["n"]})
        r["possible_duplicate_of"] = best[1] if best[0] >= DUPLICATE_SIM else None
        r["duplicate_similarity"] = round(best[0], 3) if best[1] else None
    with tx() as c:
        d = get_delivery(c, did)
        require_draft(d)
        c.execute("UPDATE photos SET analysis = ? WHERE id = ?", (dumps(result), pid))
        lines = {l["product_key"]: _line(l) for l in rows(c.execute("SELECT * FROM lines WHERE delivery_id = ?", (did,)))
                 if l["product_key"]}
        for r in result["regions"]:
            idn, q = r.get("identity"), r.get("quality")
            ev = {"photo_id": pid, "n": r["n"], "box": r["box"], "quality": q["status"] if q else None,
                  "identity_status": idn["status"] if idn else None, "p": idn["p"] if idn else None,
                  "duplicate_of": r.get("possible_duplicate_of")}
            key = idn["key"] if idn and idn["status"] in ("identified", "uncertain") else None
            if key and key in lines:
                line = lines[key]
                line["evidence"] = [e for e in line["evidence"] if not (e["photo_id"] == pid and e["n"] == r["n"])] + [ev]
                qd = line["quality_detail"] or {}
                quality = line["quality"]
                if not qd.get("manual") and q:
                    counted = [e["quality"] for e in line["evidence"] if e.get("quality") and not e.get("duplicate_of")]
                    quality = max(counted, key=QUALITY_RANK.index) if counted else quality
                c.execute("UPDATE lines SET evidence = ?, quality = ?, quality_detail = ?, updated = ? WHERE id = ?",
                          (dumps(line["evidence"]), quality, dumps({**qd, "regions": {f"{pid}:{r['n']}": q}}), now(), line["id"]))
                line["quality"] = quality
            else:
                name = next((x["name"] for x in prods if x["key"] == key), None) if key else "Unidentified item"
                cur = c.execute(
                    "INSERT INTO lines (delivery_id, product_key, name, unit, quality, quality_detail, identity, source, evidence,"
                    " position, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (did, key, name, "kg", q["status"] if q else "not_checked", dumps({"regions": {f"{pid}:{r['n']}": q}}),
                     "suggested", "detection", dumps([ev]), next_position(c, did), now()))
                if key:
                    lines[key] = _line(row(c.execute("SELECT * FROM lines WHERE id = ?", (cur.lastrowid,)).fetchone()))
        c.execute("UPDATE deliveries SET updated = ? WHERE id = ?", (now(), did))
        audit(c, who(x_qi_user), "photo.analyze", "delivery", did,
              {"photo": pid, "regions": len(result["regions"]), "how": result["how"], "stages": {
                  k: {kk: v.get(kk) for kk in ("ok", "device", "infer_ms", "error")} for k, v in result["stages"].items()}})
    with db() as c:
        return full_delivery(c, did)


# ---------------------------------------------------------------- receipt (Nuqta OCR)

@app.post("/api/deliveries/{did}/receipt")
async def upload_receipt(did: str, file: UploadFile = File(...), x_qi_user: str | None = Header(None)):
    """Store the receipt image, read it with Nuqta OCR and propose billed lines. If OCR is unavailable the image is
    still stored and the response says why, so the receiver can type the lines."""
    from ai import ocr
    data, image, ext = await read_upload(file)
    rel, sha = store_file(data, ext)
    with tx() as c:
        d = get_delivery(c, did)
        require_draft(d)
        dup = row(c.execute("SELECT id, grn_no FROM deliveries WHERE receipt_sha256 = ? AND id != ? AND status != 'cancelled'",
                            (sha, did)).fetchone())
        c.execute("UPDATE deliveries SET receipt_image = ?, receipt_sha256 = ?, mode = 'receipt', updated = ? WHERE id = ?",
                  (rel, sha, now(), did))
        audit(c, who(x_qi_user), "receipt.upload", "delivery", did, {"sha256": sha[:16]})
    warning = f"The same receipt image is already on delivery {dup['grn_no'] or dup['id']}." if dup else None
    try:
        parsed = ocr.read_receipt(data)
    except ServiceDisabled as exc:
        with db() as c:
            return {**full_delivery(c, did), "ocr_error": str(exc), "duplicate_warning": warning}
    except (QueueFull, QueueTimeout):
        raise
    except Exception as exc:  # noqa: BLE001
        with db() as c:
            return {**full_delivery(c, did), "ocr_error": f"Receipt reading failed: {exc}", "duplicate_warning": warning}
    prods_now = None
    with tx() as c:
        prods_now = products(c)
        vendor_id = d["vendor_id"]
        if not vendor_id and parsed.get("supplier"):
            v = row(c.execute("SELECT id FROM vendors WHERE name = ? OR ? LIKE '%' || name || '%'",
                              (parsed["supplier"], parsed["supplier"])).fetchone())
            vendor_id = v["id"] if v else None
        c.execute("UPDATE deliveries SET receipt_json = ?, receipt_ref = COALESCE(NULLIF(receipt_ref,''), ?),"
                  " receipt_date = COALESCE(receipt_date, ?), receipt_total = ?, receipt_currency = ?, vendor_id = ?,"
                  " updated = ? WHERE id = ?",
                  (dumps(parsed), parsed.get("reference"), parsed.get("date"), parsed.get("total"), parsed.get("currency"),
                   vendor_id, now(), did))
        existing = {l["product_key"]: l for l in rows(c.execute("SELECT * FROM lines WHERE delivery_id = ?", (did,))) if l["product_key"]}
        c.execute("DELETE FROM lines WHERE delivery_id = ? AND source = 'receipt' AND received_qty IS NULL", (did,))
        for rl in parsed["lines"]:
            key = rl["match"]["catalogue_item"] if rl["match"]["status"] == "matched" else None
            key = key if key in prods_now else None
            text = rl.get("source") or rl.get("item")
            if key and key in existing and existing[key]["source"] != "receipt":
                c.execute("UPDATE lines SET billed_qty = ?, billed_unit = ?, billed_price = ?, billed_text = ?, updated = ? WHERE id = ?",
                          (rl.get("quantity"), rl.get("unit") or "kg", rl.get("unit_price"), text, now(), existing[key]["id"]))
                continue
            c.execute("INSERT INTO lines (delivery_id, product_key, name, unit, billed_qty, billed_unit, billed_price, billed_text,"
                      " identity, source, position, quality_detail, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (did, key, prods_now[key]["name"] if key else (rl.get("item") or "Unreadable line"), "kg",
                       rl.get("quantity"), rl.get("unit") or "kg", rl.get("unit_price"), text, "suggested", "receipt",
                       next_position(c, did), dumps({"receipt_match": rl["match"], "warnings": rl.get("warnings")}), now()))
        audit(c, who(x_qi_user), "receipt.read", "delivery", did,
              {"engine": parsed["engine"], "lines": len(parsed["lines"]), "timing": parsed["timing"]})
    with db() as c:
        return {**full_delivery(c, did), "duplicate_warning": warning}


@app.get("/api/deliveries/{did}/receipt-image")
def receipt_image(did: str):
    with db() as c:
        d = get_delivery(c, did)
    if not d.get("receipt_image"):
        raise HTTPException(404)
    return FileResponse(_file(d["receipt_image"]))


@app.post("/api/receipt-words")
def learn_word(body: dict = Body(...), x_qi_user: str | None = Header(None)):
    """Remember that a receipt word means a catalogue product (used by later readings)."""
    word, key = str(body.get("word") or "").strip(), str(body.get("product_key") or "")
    if not word or not key:
        raise HTTPException(400, "word and product_key are required.")
    receipt_parse.learn(word, key)
    with tx() as c:
        audit(c, who(x_qi_user), "receipt.learn_word", "product", key, {"word": word})
    return {"ok": True}


# ---------------------------------------------------------------- lines

LINE_FIELDS = ("product_key", "name", "received_qty", "accepted_qty", "rejected_qty", "reject_reason", "quality", "identity",
               "billed_qty", "billed_unit", "billed_price", "billed_text", "decision")


def _num(v):
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"'{v}' is not a number.") from exc
    if f != f or f in (float("inf"), float("-inf")) or f < 0:
        raise HTTPException(400, "Quantities and prices must be zero or more.")
    return round(f, 3)


def apply_line_changes(c, line: dict, body: dict, prods: dict) -> dict:
    ch: dict = {}
    for k in LINE_FIELDS:
        if k in body:
            ch[k] = body[k]
    for k in ("received_qty", "accepted_qty", "rejected_qty", "billed_qty", "billed_price"):
        if k in ch:
            ch[k] = _num(ch[k])
    if "product_key" in ch:
        if ch["product_key"] and ch["product_key"] not in prods:
            raise HTTPException(400, "Unknown product.")
        if ch["product_key"]:
            dup = c.execute("SELECT id FROM lines WHERE delivery_id = ? AND product_key = ? AND id != ?",
                            (line["delivery_id"], ch["product_key"], line["id"])).fetchone()
            if dup:
                raise HTTPException(409, f"{prods[ch['product_key']]['name']} already has a line in this delivery. "
                                         "Edit that line instead.")
            ch.setdefault("name", prods[ch["product_key"]]["name"])
    if "quality" in ch:
        if ch["quality"] not in ("good", "damaged", "rotten", "mixed", "uncertain", "image_insufficient", "not_checked"):
            raise HTTPException(400, "Unknown quality status.")
        qd = loads(line.get("quality_detail"), {}) or {}
        qd["manual"] = True
        ch["quality_detail"] = dumps(qd)
    if "identity" in ch and ch["identity"] not in ("suggested", "confirmed"):
        raise HTTPException(400, "identity must be suggested or confirmed.")
    merged = {**line, **ch}
    rec = merged.get("received_qty")
    dec = ch.get("decision")
    if dec:
        if dec not in ("pending", "accept", "partial", "reject"):
            raise HTTPException(400, "Unknown decision.")
        if dec == "accept":
            if rec is None:
                raise HTTPException(400, "Enter the quantity received first.")
            ch["accepted_qty"], ch["rejected_qty"] = rec, 0.0
        elif dec == "reject":
            ch["accepted_qty"], ch["rejected_qty"] = 0.0, rec or 0.0
        elif dec == "partial":
            if rec is None:
                raise HTTPException(400, "Enter the quantity received first.")
            acc = ch.get("accepted_qty", merged.get("accepted_qty"))
            if "rejected_qty" in ch and "accepted_qty" not in ch:
                acc = round(rec - ch["rejected_qty"], 3)
            if acc is None or acc < 0 or acc > rec:
                raise HTTPException(400, "Accepted quantity must be between 0 and the quantity received.")
            ch["accepted_qty"], ch["rejected_qty"] = acc, round(rec - acc, 3)
    elif "received_qty" in ch and line.get("decision") in ("accept", "partial", "reject"):
        # quantity changed after a decision: keep the decision consistent
        if line["decision"] == "accept":
            ch["accepted_qty"], ch["rejected_qty"] = rec, 0.0
        elif line["decision"] == "reject":
            ch["accepted_qty"], ch["rejected_qty"] = 0.0, rec
        else:
            rej = min(line.get("rejected_qty") or 0.0, rec or 0.0)
            ch["accepted_qty"], ch["rejected_qty"] = round((rec or 0) - rej, 3), rej
    elif ("accepted_qty" in ch or "rejected_qty" in ch) and rec is not None:
        acc = ch.get("accepted_qty", merged.get("accepted_qty"))
        rej = ch.get("rejected_qty", merged.get("rejected_qty"))
        if "rejected_qty" in ch and "accepted_qty" not in ch:
            acc = round(rec - (rej or 0), 3)
        if "accepted_qty" in ch and "rejected_qty" not in ch:
            rej = round(rec - (acc or 0), 3)
        if acc is None or acc < 0 or rej is None or rej < 0:
            raise HTTPException(400, "Accepted and rejected must add up to the quantity received.")
        ch["accepted_qty"], ch["rejected_qty"] = acc, rej
        ch["decision"] = rules.decision_for(rec, acc)
    if ch:
        ch["updated"] = now()
        c.execute(f"UPDATE lines SET {', '.join(f'{k} = ?' for k in ch)} WHERE id = ?", (*ch.values(), line["id"]))
    return ch


@app.post("/api/deliveries/{did}/lines")
def add_line(did: str, body: dict = Body(...), x_qi_user: str | None = Header(None)):
    with tx() as c:
        require_draft(get_delivery(c, did))
        prods = products(c)
        key = body.get("product_key") or None
        if key and key not in prods:
            raise HTTPException(400, "Unknown product.")
        if key and c.execute("SELECT 1 FROM lines WHERE delivery_id = ? AND product_key = ?", (did, key)).fetchone():
            raise HTTPException(409, f"{prods[key]['name']} is already on this delivery.")
        cur = c.execute("INSERT INTO lines (delivery_id, product_key, name, unit, identity, source, position, updated)"
                        " VALUES (?,?,?,?,?,?,?,?)",
                        (did, key, prods[key]["name"] if key else (body.get("name") or "New product"), "kg",
                         "confirmed" if key else "suggested", body.get("source") or "manual", next_position(c, did), now()))
        line = row(c.execute("SELECT * FROM lines WHERE id = ?", (cur.lastrowid,)).fetchone())
        apply_line_changes(c, line, {k: v for k, v in body.items() if k not in ("product_key", "name", "source")}, prods)
        audit(c, who(x_qi_user), "line.add", "delivery", did, {"line": cur.lastrowid, **body})
    with db() as c:
        return full_delivery(c, did)


@app.patch("/api/lines/{lid}")
def edit_line(lid: int, body: dict = Body(...), x_qi_user: str | None = Header(None)):
    with tx() as c:
        line = row(c.execute("SELECT * FROM lines WHERE id = ?", (lid,)).fetchone())
        if not line:
            raise HTTPException(404, "Line not found.")
        require_draft(get_delivery(c, line["delivery_id"]))
        ch = apply_line_changes(c, line, body, products(c))
        c.execute("UPDATE deliveries SET updated = ? WHERE id = ?", (now(), line["delivery_id"]))
        audit(c, who(x_qi_user), "line.update", "delivery", line["delivery_id"], {"line": lid, **{k: v for k, v in ch.items() if k != "quality_detail"}})
    with db() as c:
        return full_delivery(c, line["delivery_id"])


@app.delete("/api/lines/{lid}")
def delete_line(lid: int, x_qi_user: str | None = Header(None)):
    with tx() as c:
        line = row(c.execute("SELECT * FROM lines WHERE id = ?", (lid,)).fetchone())
        if not line:
            raise HTTPException(404)
        require_draft(get_delivery(c, line["delivery_id"]))
        c.execute("DELETE FROM lines WHERE id = ?", (lid,))
        audit(c, who(x_qi_user), "line.delete", "delivery", line["delivery_id"], {"line": lid, "name": line["name"]})
    with db() as c:
        return full_delivery(c, line["delivery_id"])


# ---------------------------------------------------------------- voice

@app.post("/api/voice/transcribe")
async def transcribe(file: UploadFile = File(...)):
    from ai import voice
    data = await file.read(10 * 2**20 + 1)
    if len(data) > 10 * 2**20:
        raise HTTPException(413, "Recording is too long.")
    with db() as c:
        hints = [p["name"] for p in products(c).values()]
    return voice.transcribe(data, hints)


@app.post("/api/deliveries/{did}/voice/parse")
def voice_parse(did: str, body: dict = Body(...)):
    text = str(body.get("text") or "")[:500]
    with db() as c:
        prods = products(c)
        get_delivery(c, did)
    cands = [{"key": k, "name": p["name"], "aliases": [a for a in p["aliases"] if a.isascii()]} for k, p in prods.items()]
    return voice_commands.parse(text, cands)


@app.post("/api/deliveries/{did}/voice/apply")
def voice_apply(did: str, body: dict = Body(...), x_qi_user: str | None = Header(None)):
    """Apply ONE proposal the user tapped to confirm. Never confirms a delivery."""
    p = body.get("proposal") or {}
    action, key = p.get("action"), p.get("product_key")
    if action not in ("set_received", "reject", "confirm"):
        raise HTTPException(400, "Unknown voice action.")
    with tx() as c:
        require_draft(get_delivery(c, did))
        prods = products(c)
        if key not in prods:
            raise HTTPException(400, "Unknown product.")
        line = row(c.execute("SELECT * FROM lines WHERE delivery_id = ? AND product_key = ?", (did, key)).fetchone())
        if not line:
            cur = c.execute("INSERT INTO lines (delivery_id, product_key, name, unit, identity, source, position, updated)"
                            " VALUES (?,?,?,?,?,?,?,?)", (did, key, prods[key]["name"], "kg", "suggested", "voice",
                                                         next_position(c, did), now()))
            line = row(c.execute("SELECT * FROM lines WHERE id = ?", (cur.lastrowid,)).fetchone())
        qty = _num(p.get("qty"))
        if action in ("set_received", "reject") and p.get("unit") not in (None, "kg"):
            base = rules.to_base(qty, p["unit"], prods[key])
            if base is None:
                raise HTTPException(400, f"No approved conversion from {p['unit']} to kg for {prods[key]['name']}.")
            qty = round(base, 3)
        if action == "set_received":
            apply_line_changes(c, line, {"received_qty": qty}, prods)
        elif action == "reject":
            rec = line.get("received_qty")
            if rec is None:
                raise HTTPException(400, f"Enter the quantity received for {prods[key]['name']} before rejecting part of it.")
            if qty > rec:
                raise HTTPException(400, f"Cannot reject {qty:g} kg; only {rec:g} kg was received.")
            apply_line_changes(c, line, {"rejected_qty": qty, "reject_reason": line.get("reject_reason") or "Rejected by voice"}, prods)
        else:
            apply_line_changes(c, line, {"identity": "confirmed"}, prods)
        audit(c, who(x_qi_user), "voice.apply", "delivery", did, p)
    with db() as c:
        return full_delivery(c, did)


# ---------------------------------------------------------------- confirmation and GRN

@app.post("/api/deliveries/{did}/confirm")
def confirm(did: str, idempotency_key: str | None = Header(None), x_qi_user: str | None = Header(None)):
    """Confirm the delivery and create the Goods Received Note in one transaction, with the RMS outbox entry.
    Repeating the call (double tap, lost reply) returns the same GRN instead of creating another."""
    if idempotency_key:
        with db() as c:
            hit = row(c.execute("SELECT route, response FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone())
        if hit:
            if hit["route"] != f"confirm:{did}":
                raise HTTPException(409, "This Idempotency-Key was already used for a different delivery.")
            return loads(hit["response"])
    with tx() as c:
        d = get_delivery(c, did)
        if d["status"] == "confirmed":
            g = row(c.execute("SELECT payload FROM grns WHERE delivery_id = ?", (did,)).fetchone())
            return {"grn": loads(g["payload"]), "repeat": True}
        require_draft(d)
        prods = products(c)
        lines = [_line(r) for r in rows(c.execute("SELECT * FROM lines WHERE delivery_id = ? ORDER BY position, id", (did,)))]
        problems = rules.confirm_problems(d, lines, prods)
        if problems:
            raise HTTPException(422, {"message": "The delivery cannot be confirmed yet.", "problems": problems})
        if d.get("receipt_ref"):
            other = row(c.execute("SELECT grn_no FROM deliveries WHERE vendor_id = ? AND lower(receipt_ref) = lower(?) AND"
                                  " status = 'confirmed' AND id != ?", (d["vendor_id"], d["receipt_ref"], did)).fetchone())
            if other:
                raise HTTPException(409, f"Receipt {d['receipt_ref']} from this vendor was already received as {other['grn_no']}.")
        today = date.today().strftime("%Y%m%d")
        n = c.execute("SELECT COUNT(*) FROM grns WHERE grn_no LIKE ?", (f"GRN-{today}-%",)).fetchone()[0] + 1
        grn_no = f"GRN-{today}-{n:03d}"
        ts = now()
        comp = rules.compare(lines, prods, d["mode"] == "receipt")
        status_by_line = {r["line_id"]: r for r in comp["rows"]}
        grn = {
            "grn_no": grn_no, "delivery_id": did, "mode": d["mode"], "vendor": d["vendor_name"], "vendor_id": d["vendor_id"],
            "receipt_ref": d.get("receipt_ref"), "receipt_date": d.get("receipt_date"), "currency": d.get("receipt_currency"),
            "confirmed_by": who(x_qi_user), "confirmed_at": ts, "demo": bool(d["demo"]),
            "lines": [{
                "product_key": l["product_key"], "name": prods[l["product_key"]]["name"], "unit": "kg",
                "rms_id": prods[l["product_key"]].get("rms_id"),
                "billed": status_by_line[l["id"]]["billed"], "received": l["received_qty"] or 0.0,
                "accepted": l["accepted_qty"] or 0.0, "rejected": l["rejected_qty"] or 0.0,
                "reject_reason": l.get("reject_reason"), "quality": l["quality"], "decision": l["decision"],
                "unit_price": l.get("billed_price"), "comparison": status_by_line[l["id"]]["status"],
                "evidence_photos": sorted({e["photo_id"] for e in l["evidence"]}),
            } for l in lines],
        }
        grn["totals"] = {k: round(sum(x[k] for x in grn["lines"]), 3) for k in ("received", "accepted", "rejected")}
        c.execute("UPDATE deliveries SET status = 'confirmed', grn_no = ?, confirmed_by = ?, confirmed_at = ?, updated = ?"
                  " WHERE id = ?", (grn_no, who(x_qi_user), ts, ts, did))
        c.execute("INSERT INTO grns (grn_no, delivery_id, payload, created, created_by) VALUES (?,?,?,?,?)",
                  (grn_no, did, dumps(grn), ts, who(x_qi_user)))
        c.execute("INSERT INTO rms_outbox (grn_no, payload, updated) VALUES (?,?,?)", (grn_no, dumps(rms.payload(grn)), ts))
        response = {"grn": grn, "repeat": False}
        if idempotency_key:
            c.execute("INSERT INTO idempotency (key, route, response, created) VALUES (?,?,?,?)",
                      (idempotency_key, f"confirm:{did}", dumps(response), ts))
        audit(c, who(x_qi_user), "delivery.confirm", "delivery", did, {"grn": grn_no, "totals": grn["totals"]})
    response["rms"] = rms.flush(grn_no)
    return response


@app.get("/api/grns")
def list_grns(limit: int = 200):
    with db() as c:
        return [loads(r["payload"]) for r in c.execute("SELECT payload FROM grns ORDER BY id DESC LIMIT ?", (limit,))]


@app.get("/api/grns/{grn_no}")
def read_grn(grn_no: str):
    with db() as c:
        g = row(c.execute("SELECT payload FROM grns WHERE grn_no = ?", (grn_no,)).fetchone())
        ob = row(c.execute("SELECT status, attempts, response, updated FROM rms_outbox WHERE grn_no = ?", (grn_no,)).fetchone())
    if not g:
        raise HTTPException(404, "GRN not found.")
    return {**loads(g["payload"]), "rms": ob}


# ---------------------------------------------------------------- inventory, rejected, reports

@app.get("/api/inventory")
def inventory():
    """Goods accepted through Qi, per product. This is NOT the RMS stock balance (the RMS stays the system of record)."""
    with db() as c:
        prods = products(c)
        totals: dict[str, dict] = {}
        for r in c.execute("SELECT g.payload, o.status FROM grns g LEFT JOIN rms_outbox o ON o.grn_no = g.grn_no"):
            p = loads(r["payload"], {})
            for l in p.get("lines", []):
                t = totals.setdefault(l["product_key"], {"product_key": l["product_key"], "name": l["name"], "unit": "kg",
                                                          "accepted": 0.0, "rejected": 0.0, "deliveries": 0, "sent_to_rms": 0.0,
                                                          "last_received": None})
                t["accepted"] += l["accepted"]
                t["rejected"] += l["rejected"]
                t["deliveries"] += 1
                if r["status"] == "sent":
                    t["sent_to_rms"] += l["accepted"]
                t["last_received"] = max(filter(None, [t["last_received"], p["confirmed_at"]]))
    out = sorted(totals.values(), key=lambda t: t["name"])
    for t in out:
        for k in ("accepted", "rejected", "sent_to_rms"):
            t[k] = round(t[k], 3)
    return {"items": out, "products_in_catalogue": len(prods), "rms_mode": settings.rms_mode}


@app.get("/api/rejected")
def rejected():
    with db() as c:
        out = []
        for g in c.execute("SELECT payload FROM grns ORDER BY id DESC"):
            p = loads(g["payload"], {})
            for l in p.get("lines", []):
                if l["rejected"] > 0:
                    out.append({"grn_no": p["grn_no"], "vendor": p["vendor"], "confirmed_at": p["confirmed_at"],
                                "delivery_id": p["delivery_id"], **l})
        return out


@app.get("/api/reports")
def reports(days: int = 30):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with db() as c:
        grns = [loads(r["payload"]) for r in c.execute("SELECT payload FROM grns WHERE created >= ? ORDER BY id", (since,))]
        runs = rows(c.execute("SELECT service, device, COUNT(*) n, SUM(ok) ok, AVG(infer_ms) avg_ms, MAX(infer_ms) max_ms,"
                              " AVG(load_ms) avg_load_ms FROM ai_runs WHERE ts >= ? GROUP BY service, device", (since,)))
    by_vendor: dict[str, dict] = {}
    by_day: dict[str, dict] = {}
    by_reason: dict[str, float] = {}
    by_quality: dict[str, int] = {}
    for g in grns:
        v = by_vendor.setdefault(g["vendor"] or "Unknown", {"vendor": g["vendor"] or "Unknown", "deliveries": 0, "received": 0.0,
                                                             "accepted": 0.0, "rejected": 0.0, "mismatch_lines": 0, "lines": 0})
        v["deliveries"] += 1
        day = by_day.setdefault(g["confirmed_at"][:10], {"day": g["confirmed_at"][:10], "accepted": 0.0, "rejected": 0.0, "deliveries": 0})
        day["deliveries"] += 1
        for l in g["lines"]:
            v["received"] += l["received"]
            v["accepted"] += l["accepted"]
            v["rejected"] += l["rejected"]
            v["lines"] += 1
            v["mismatch_lines"] += l["comparison"] in ("short", "over", "missing", "extra")
            day["accepted"] += l["accepted"]
            day["rejected"] += l["rejected"]
            if l["rejected"]:
                by_reason[l.get("reject_reason") or "No reason"] = by_reason.get(l.get("reject_reason") or "No reason", 0) + l["rejected"]
            by_quality[l["quality"]] = by_quality.get(l["quality"], 0) + 1
    for v in by_vendor.values():
        v["acceptance_rate"] = round(v["accepted"] / v["received"], 4) if v["received"] else None
        for k in ("received", "accepted", "rejected"):
            v[k] = round(v[k], 2)
    return {"days": days, "grns": len(grns), "by_vendor": sorted(by_vendor.values(), key=lambda v: -v["received"]),
            "by_day": sorted(by_day.values(), key=lambda d: d["day"]), "rejected_by_reason": by_reason,
            "quality_counts": by_quality, "ai_runs": runs}


# ---------------------------------------------------------------- AI settings and status

@app.get("/api/ai/status")
def ai_status():
    return runtime.status()


@app.post("/api/ai/{name}/load")
def ai_load(name: str, x_qi_user: str | None = Header(None)):
    if name not in runtime.specs:
        raise HTTPException(404)
    _, ms = runtime.get(name)
    with tx() as c:
        audit(c, who(x_qi_user), "ai.load", "ai", name, {"load_ms": round(ms, 1)})
    return runtime.status()


@app.post("/api/ai/{name}/unload")
def ai_unload(name: str, x_qi_user: str | None = Header(None)):
    if name not in runtime.specs:
        raise HTTPException(404)
    runtime.unload(name)
    with tx() as c:
        audit(c, who(x_qi_user), "ai.unload", "ai", name)
    return runtime.status()


@app.post("/api/ai/{name}/enabled")
def ai_enable(name: str, body: dict = Body(...), x_qi_user: str | None = Header(None)):
    if name not in runtime.specs:
        raise HTTPException(404)
    on = bool(body.get("on"))
    runtime.set_enabled(name, on)
    with tx() as c:
        c.execute("INSERT INTO settings_kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                  (f"ai.enabled.{name}", "1" if on else "0"))
        audit(c, who(x_qi_user), "ai.enable" if on else "ai.disable", "ai", name)
    return runtime.status()


@app.get("/api/ai/runs")
def ai_runs(limit: int = 100):
    with db() as c:
        return rows(c.execute("SELECT * FROM ai_runs ORDER BY id DESC LIMIT ?", (min(limit, 1000),)))


# ---------------------------------------------------------------- audit, RMS outbox

@app.get("/api/audit")
def audit_log(limit: int = 200, entity_id: str | None = None):
    with db() as c:
        if entity_id:
            rs = c.execute("SELECT * FROM audit WHERE entity_id = ? ORDER BY id DESC LIMIT ?", (entity_id, limit))
        else:
            rs = c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (min(limit, 2000),))
        out = rows(rs)
    for r in out:
        r["detail"] = loads(r["detail"], {})
    return out


@app.get("/api/rms/outbox")
def rms_outbox():
    with db() as c:
        out = rows(c.execute("SELECT id, grn_no, status, attempts, response, updated FROM rms_outbox ORDER BY id DESC LIMIT 200"))
    return {"mode": settings.rms_mode, "items": out}


@app.post("/api/rms/flush")
def rms_flush():
    return rms.flush()


# ---------------------------------------------------------------- demo data (always labelled)

@app.post("/api/demo/delivery")
def demo_delivery(x_qi_user: str | None = Header(None)):
    """A demo delivery using a frame of the product video (AI-generated imagery, illustrative only)."""
    src = SAMPLES / "video-crates-19.jpg"
    if not settings.demo_data or not src.exists():
        raise HTTPException(404, "Demo data is switched off.")
    data = src.read_bytes()
    rel, sha = store_file(data, "jpg")
    did = uuid.uuid4().hex[:12]
    with Image.open(io.BytesIO(data)) as im:
        w, h = im.size
        from ai import image_check
        check = image_check.check(im.convert("RGB"), "photo")
    with tx() as c:
        v = row(c.execute("SELECT id FROM vendors WHERE name = 'Green Valley Produce'").fetchone())
        c.execute("INSERT INTO deliveries (id, mode, vendor_id, notes, demo, created_by, created, updated) VALUES (?,?,?,?,1,?,?,?)",
                  (did, "no_receipt", v["id"] if v else None, "Demo: photo is a frame from the product video (illustrative).",
                   who(x_qi_user), now(), now()))
        c.execute("INSERT INTO photos (delivery_id, kind, path, sha256, width, height, image_check, demo, created)"
                  " VALUES (?,?,?,?,?,?,?,1,?)", (did, "goods", rel, sha, w, h, dumps(check), now()))
        audit(c, who(x_qi_user), "demo.create", "delivery", did)
    with db() as c:
        return full_delivery(c, did)


# ---------------------------------------------------------------- frontend (built React app)

DIST = APP_ROOT / "frontend" / "dist"
if (DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str, request: Request):
    if path.startswith("api/"):
        raise HTTPException(404)
    target = (DIST / path).resolve()
    if path and DIST.resolve() in target.parents and target.is_file():
        return FileResponse(target)
    index = DIST / "index.html"
    if index.exists():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"detail": "Frontend not built. Run: cd frontend && npm run build"}, status_code=503)
