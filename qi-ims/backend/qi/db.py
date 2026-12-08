"""Local SQLite storage for receiving work (temporary by design: the RMS remains the inventory system of record).

- WAL mode + busy timeout so several users can read while one writes.
- Numbered migrations in MIGRATIONS; the applied version is kept in schema_migrations.
- `tx()` opens BEGIN IMMEDIATE so a confirmation takes the write lock before it reads, which makes
  duplicate checks and GRN numbering race-free.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .config import settings

DB_PATH = Path(settings.data_dir) / "qi.sqlite3"

MIGRATIONS: list[tuple[int, str]] = [
    (1, """
    CREATE TABLE users (
        id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('admin','manager','receiver','viewer')),
        pw_hash TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL, last_login TEXT);
    CREATE TABLE vendors (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, code TEXT, phone TEXT, notes TEXT,
        rms_id TEXT, active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL, demo INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE products (
        id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'vegetable',
        unit TEXT NOT NULL DEFAULT 'kg', aliases TEXT NOT NULL DEFAULT '[]', conversions TEXT NOT NULL DEFAULT '{}',
        ref_price REAL, rms_id TEXT, active INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE deliveries (
        id TEXT PRIMARY KEY, mode TEXT NOT NULL CHECK (mode IN ('no_receipt','receipt')),
        vendor_id INTEGER REFERENCES vendors(id), status TEXT NOT NULL DEFAULT 'draft'
            CHECK (status IN ('draft','confirmed','cancelled')),
        receipt_ref TEXT, receipt_date TEXT, receipt_total REAL, receipt_currency TEXT,
        receipt_json TEXT, receipt_image TEXT, receipt_sha256 TEXT,
        grn_no TEXT UNIQUE, notes TEXT, demo INTEGER NOT NULL DEFAULT 0,
        created_by TEXT, created TEXT NOT NULL, updated TEXT NOT NULL, confirmed_by TEXT, confirmed_at TEXT);
    -- one confirmed delivery per vendor receipt number
    CREATE UNIQUE INDEX deliveries_vendor_ref ON deliveries(vendor_id, receipt_ref COLLATE NOCASE)
        WHERE receipt_ref IS NOT NULL AND receipt_ref <> '' AND status = 'confirmed';
    CREATE TABLE photos (
        id INTEGER PRIMARY KEY, delivery_id TEXT NOT NULL REFERENCES deliveries(id) ON DELETE CASCADE,
        kind TEXT NOT NULL DEFAULT 'goods' CHECK (kind IN ('goods','receipt')),
        path TEXT NOT NULL, sha256 TEXT NOT NULL, width INTEGER, height INTEGER,
        image_check TEXT, analysis TEXT, demo INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL,
        UNIQUE (delivery_id, sha256));
    CREATE TABLE lines (
        id INTEGER PRIMARY KEY, delivery_id TEXT NOT NULL REFERENCES deliveries(id) ON DELETE CASCADE,
        product_key TEXT, name TEXT NOT NULL, unit TEXT NOT NULL DEFAULT 'kg',
        billed_qty REAL, billed_unit TEXT, billed_price REAL, billed_text TEXT,
        received_qty REAL, accepted_qty REAL, rejected_qty REAL, reject_reason TEXT,
        quality TEXT NOT NULL DEFAULT 'not_checked', quality_detail TEXT,
        identity TEXT NOT NULL DEFAULT 'suggested' CHECK (identity IN ('suggested','confirmed')),
        decision TEXT NOT NULL DEFAULT 'pending' CHECK (decision IN ('pending','accept','partial','reject')),
        source TEXT NOT NULL DEFAULT 'manual', evidence TEXT NOT NULL DEFAULT '[]',
        position INTEGER NOT NULL DEFAULT 0, updated TEXT NOT NULL);
    CREATE INDEX lines_delivery ON lines(delivery_id);
    CREATE TABLE grns (
        id INTEGER PRIMARY KEY, grn_no TEXT NOT NULL UNIQUE, delivery_id TEXT NOT NULL UNIQUE REFERENCES deliveries(id),
        payload TEXT NOT NULL, created TEXT NOT NULL, created_by TEXT);
    CREATE TABLE rms_outbox (
        id INTEGER PRIMARY KEY, grn_no TEXT NOT NULL UNIQUE, payload TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','failed')),
        attempts INTEGER NOT NULL DEFAULT 0, response TEXT, updated TEXT NOT NULL);
    CREATE TABLE audit (
        id INTEGER PRIMARY KEY, ts TEXT NOT NULL, username TEXT, action TEXT NOT NULL, entity TEXT,
        entity_id TEXT, detail TEXT);
    CREATE INDEX audit_ts ON audit(ts);
    CREATE TABLE idempotency (
        key TEXT PRIMARY KEY, route TEXT NOT NULL, response TEXT NOT NULL, created TEXT NOT NULL);
    CREATE TABLE ai_runs (
        id INTEGER PRIMARY KEY, ts TEXT NOT NULL, service TEXT NOT NULL, model TEXT, device TEXT,
        ok INTEGER NOT NULL, queue_ms REAL, load_ms REAL, infer_ms REAL, vram_mb REAL, rss_mb REAL, error TEXT);
    CREATE TABLE settings_kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """),
]

_local = threading.local()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def migrate() -> int:
    conn = connect()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied TEXT NOT NULL)")
        done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
        for version, sql in MIGRATIONS:
            if version in done:
                continue
            conn.execute("BEGIN IMMEDIATE")
            try:
                for statement in [s for s in sql.split(";") if s.strip()]:
                    conn.execute(statement)
                conn.execute("INSERT INTO schema_migrations VALUES (?, ?)", (version, now()))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return max([v for v, _ in MIGRATIONS])
    finally:
        conn.close()


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    """Autocommit connection for reads and single statements."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    """One write transaction (BEGIN IMMEDIATE): all or nothing."""
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def row(r: sqlite3.Row | None) -> dict | None:
    return dict(r) if r is not None else None


def rows(rs) -> list[dict]:
    return [dict(r) for r in rs]


def loads(value, default=None):
    if value in (None, ""):
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def audit(conn: sqlite3.Connection, username: str | None, action: str, entity: str = "", entity_id: str = "",
          detail: dict | None = None) -> None:
    conn.execute("INSERT INTO audit (ts, username, action, entity, entity_id, detail) VALUES (?,?,?,?,?,?)",
                 (now(), username, action, entity, str(entity_id or ""), dumps(detail or {})))
