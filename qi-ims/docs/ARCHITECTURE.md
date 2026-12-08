# Architecture: Inventory Management System powered by Qi

Qi validates vendor supplies at goods receiving: what arrived, how much (weighed by the receiver), its visible
quality, and how it compares with the vendor's receipt. It is **not** the inventory system of record: accepted goods
go to the existing RMS through a connector.

```
 Browser (desktop / tablet / phone)
   React + TypeScript (Vite build in frontend/dist), X-Qi-User header on every request
        │  same origin: /api/*  (Vite dev server proxies /api to 127.0.0.1:8800)
        ▼
 FastAPI  backend/qi/main.py  ─────────────── serves frontend/dist for every other path
   │  business rules  qi/rules.py (comparison, conversion, confirmation checks)
   │  voice parser    qi/voice_commands.py (deterministic)
   │  storage         qi/db.py → SQLite (WAL, numbered migrations, BEGIN IMMEDIATE transactions)
   │  RMS connector   qi/rms.py → outbox table → stub ledger (now) / HTTP (later)
   │
   └─ AI layer  backend/ai/  (separate from business logic; each service can be switched off)
        runtime.py   lazy load, idle unload, per-accelerator queue (GPU 1, NPU 1, CPU 2), budget, measured timings
        ocr.py       Nuqta OCR (worker process on Arc GPU | vLLM over HTTP | in-process) → receipt_parse.py rules
        detect.py    Grounding DINO tiny (CPU)
        siglip.py    SigLIP2 (OpenVINO on NPU): identification + tile-based visual quality (quality.py)
        vlm.py       Qwen3-VL 2B int4 (OpenVINO GenAI on GPU): only adds doubt to quality, never removes it
        voice.py     faster-whisper small.en (CPU)
        image_check  blur / light / contrast / resolution, no model
```

## Rules that hold everywhere

- **No simulated AI output.** A missing or switched-off model raises `ServiceDisabled` → HTTP 503 with the reason;
  the dashboard shows "… not available: reason". Since 8 Dec 2026 `POST /api/photos/{id}/analyze` also answers 503
  (and stores nothing) when neither detection nor identification ran, instead of creating a whole-photo
  "Unidentified item".
- **No kilograms from photos.** Detections create lines without quantities; quantities come from keyboard, voice
  (after a tap on Apply) or later a scale.
- **Voice never confirms a delivery.** `voice/apply` accepts one proposal of `set_received`, `reject` or `confirm`
  (one product's identity). Whole-delivery commands are refused by the parser.
- **Deterministic comparison.** Billed quantities are converted to kg using the catalogue's approved conversions
  only (`unit_unknown` otherwise). Tolerance: max(0.05 kg, 0.5 %).
- **Confirmation is one transaction** (`BEGIN IMMEDIATE`): checks, GRN number, GRN payload, RMS outbox row and
  idempotency record commit together. A repeated `Idempotency-Key` returns the same GRN; a key used for another
  delivery is refused (409); a second confirm of the same delivery returns the existing GRN. A vendor's receipt
  number can be received once (409 plus a unique index).

## Data (SQLite, `data/qi.sqlite3`)

`vendors`, `products` (aliases, conversions), `deliveries` (draft → confirmed | cancelled), `photos` (image check,
analysis JSON), `lines` (billed side + received/accepted/rejected, quality, identity, decision, evidence),
`grns` (frozen JSON payload), `rms_outbox`, `audit`, `idempotency`, `ai_runs` (measured timings), `settings_kv`,
`users` (created for later; login is off). Uploads are stored by SHA-256 under `data/uploads/`.

Backup: stop the server (or use `sqlite3 qi.sqlite3 ".backup qi-backup.sqlite3"` while it runs) and copy the
`data/` folder. Restore by putting the folder back. The RMS remains the record of stock, so losing Qi data loses
receiving evidence, not stock balances.

## Frontend (`frontend/src`)

| File | Role |
|---|---|
| `api.ts` | fetch wrapper: X-Qi-User, `detail` → message, kinds offline / unavailable / busy / blocked / error, UUID for Idempotency-Key |
| `ui.tsx` | `useApi` hook, Loading / Processing / Empty / ErrorBox / View states, badges, modal, formatting |
| `App.tsx` | shell: sidebar (≥1024 px) or drawer, top bar with product name and receiver name, routes |
| `delivery/*` | Photos (clickable numbered boxes), CheckDialog (top 3, product, quality tiles, override), Lines (kg, Accept/Partial/Reject, reasons, evidence thumbnails), Voice, Receipt, ComparisonTable |
| `pages/*` | Overview, NewDelivery, Receive, Comparison, Grn (print layout), Simple (inventory, history, rejected, vendors, catalogue, audit, users), Reports, AiSettings |

Routes: `/`, `/new?mode=`, `/deliveries/:id`, `/deliveries/:id/comparison`, `/comparison`, `/grns`, `/grns/:no`,
`/inventory`, `/history`, `/rejected`, `/reports`, `/vendors`, `/catalogue`, `/ai`, `/audit`, `/users`.

## API changes made in the 8 Dec cloud session

No route was renamed or added. Behaviour fixes:

1. `POST /api/photos/{pid}/analyze`: 503 "Photo analysis is not available: …" when no detection or identification
   ran (previously 200 with a fake whole-photo line).
2. `POST /api/deliveries/{id}/confirm`: an `Idempotency-Key` already used for a different delivery → 409.
3. `PATCH /api/lines/{id}` accepts `billed_text` (item as written on the receipt, for manual receipt entry).
4. `qi/rms.flush()` result: `status` is now `sent` / `failed`; the HTTP code moved to `http_status`
   (it used to overwrite `status`).
5. Voice parser: decimals in digits ("15.5") no longer split at the dot; "do" (Hindi two) and "a" count as numbers
   before a unit ("aloo do kilo").
6. Receipt parser: a whole HTML table on one line no longer turns the "Total" column header into the document
   total; table rows are not used as the supplier name; "وصل رقم" is read as the receipt number.

## Security notes (login off)

Anyone who can reach port 8800 can change data. Keep `QI_HOST=127.0.0.1` (or the shop LAN only) until accounts and
roles are switched on. Uploads are size-limited, verified as JPEG/PNG/WEBP by Pillow, stored by hash, and served only
from the data folder. Secrets (RMS token) come from the environment or `.env`, which git ignores.
