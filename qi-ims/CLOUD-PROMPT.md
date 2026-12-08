# Prompt for the cloud Claude session

Copy everything below the line into Claude Code on the web, together with the zip.

---

You are continuing the build of **Inventory Management System powered by Qi**. It is a vendor supply validation dashboard for fresh produce receiving. The code is in the attached zip (`qi-ims`). Unzip it and work inside it.

## Read first

1. `HANDOVER-2026-12-08.md`: what is built, what was measured, and the next steps.
2. `REQUIREMENTS.md`: the original product request and the decisions the user made later. Later decisions override the original request.
3. `backend/qi/main.py`: the API that the dashboard must use. Do not rename existing routes.

## Constraints you must respect

- **No AI models or GPU are available in this cloud session.** The models live on the user's laptop: Intel Arc GPU and NPU with OpenVINO, Nuqta in `runtime/nuqta-xpu`, which is not in the zip.
  - Do not download models.
  - Do not change the AI code paths in `backend/ai/` except to fix clear bugs.
  - When a model is missing, the backend already answers 503 with a reason. The dashboard must show that clearly, for example "Receipt reader not available: …".
  - Never show simulated or invented AI results as real. You may use mocks in automated tests only.
- **Never estimate kilograms from a photo.** Quantities come from the receiver: keyboard, voice, or a scale later.
- **Storage:** SQLite only, which is temporary local storage. The user's existing RMS stays the inventory system of record, so accepted goods go to it through `backend/qi/rms.py` (a stub for now). Do not add PostgreSQL, Docker, queues or microservices.
- **No login for now.** The person types their name once. The frontend stores it and sends it in the `X-Qi-User` header on every request. The backend writes it to the audit log.
- **Branding:**
  - Product name: "Inventory Management System powered by Qi".
  - Clean white and green look: primary green `#17683b`, light green `#e8f3ec`, ink `#14201a`.
  - No "System C" anywhere.
  - Must work on desktop, tablet and phone (check at 1440, 820 and 390 px wide).
- **Demo data:** the demo vendors and catalogue are fictional. Keep demo items labelled as demo. The sample photos in `samples/video-crates-*.jpg` are frames from an AI-generated product video, so label them as illustrative.
- **Report only what you actually ran.** Do not invent accuracy figures, confidence scores or timings.

## Your task: build the React dashboard (`frontend/`, Vite + React + TypeScript)

`react-router-dom` and `lucide-react` are already in `package.json`. Run `npm install`, then:

1. **App shell.**
   - Sidebar on desktop, drawer on mobile, with all pages listed below.
   - Top bar with the product name and the receiver's name.
   - An API client that sends `X-Qi-User`, shows errors from `detail`, and handles these states: loading, empty, processing, offline (fetch failed) and error.
   - Set up a Vite dev proxy for `/api` to `http://127.0.0.1:8800`.
   - Build output goes to `frontend/dist`; FastAPI already serves it.
2. **Overview** (`GET /api/overview`): today's GRNs, kg accepted and rejected, open drafts, open quality issues, RMS outbox status, recent deliveries, and AI service status.
3. **New delivery:** choose "Receive without a receipt" or "Receive with a receipt" and a vendor, then call `POST /api/deliveries`. Add a "Try the demo delivery" button that calls `POST /api/demo/delivery`.
4. **Receive without a receipt** (the main screen; see the reference description in REQUIREMENTS.md):
   - **Photos:** upload or take photos (`<input type=file accept=image/* capture=environment multiple>`), then `POST /api/deliveries/{id}/photos`. Show each photo's image check and its problems.
   - **Analyse:** "Analyse photo" calls `POST /api/photos/{pid}/analyze` and can take 10–30 s, so show progress.
   - **Boxes:** draw each region's box (`region.box` = x, y, w, h as fractions) as a numbered, clickable overlay over the image.
     - Green: identified and good.
     - Amber: uncertain, unknown, or a quality issue.
     - Grey dashed: `possible_duplicate_of` is set. Show the label "possibly the same crate as photo X #n", and don't count that crate.
   - **"Check it" dialog:** the top 3 suggestions from `identity.top`, a product selector, the quality result (status, reasons, `defects`, and suspicious tiles drawn on the crop) and its note. It also has these buttons:
     - "Confirm product", which sends `PATCH /api/lines/{id}` with `{identity: "confirmed", product_key}`.
     - A manual quality override, which sends `{quality}`.
   - **Products list:** one line per product with:
     - received kg as a number input (`received_qty`);
     - decision buttons Accept / Partial / Reject. Partial asks for the accepted kg, and any rejected quantity asks for a reason;
     - a quality badge;
     - evidence thumbnails.
   - **Voice box:**
     - A text input, and a microphone button that records with MediaRecorder and calls `POST /api/voice/transcribe`.
     - Then call `POST /api/deliveries/{id}/voice/parse`.
     - Show the recognised text, then each proposal as a card with its own "Apply" button, which calls `POST /api/deliveries/{id}/voice/apply` with a single proposal.
     - Show `refused` and `unclear` items in plain words.
     - Voice must never confirm the delivery.
   - **Problems:** show the list `delivery.problems` (blocking items).
   - **Confirm:** "Confirm goods received" is disabled while there are problems. It calls `POST /api/deliveries/{id}/confirm` with an `Idempotency-Key` header (a UUID created once per delivery screen) and then opens the GRN.
5. **Receive with a receipt:**
   - Upload the receipt with `POST /api/deliveries/{id}/receipt`. This runs Nuqta OCR and can be slow, or return `ocr_error`. If it does, keep manual entry available.
   - Show the receipt image (`receipt_image_url`) on the left and the editable extracted lines on the right.
   - Header fields: vendor, receipt number, date and total.
   - Line fields: item as written (`billed_text`), product, billed qty, unit and price, plus a warnings column.
   - Show `receipt_checks` (arithmetic) and `duplicate_warning`.
   - Then reuse the photo, line and voice components.
6. **Receipt comparison:**
   - A table from `delivery.comparison.rows` with status chips: ok, missing, extra, short, over, quality, unit_unknown, unidentified, pending.
   - Show the issues text and a `summary` count bar.
   - Corrections go back to the line PATCH.
7. **Goods Received Note** (`GET /api/grns/{no}`): a print-friendly layout using `@media print`, with a Print button calling `window.print`. Show billed, received, accepted and rejected per line, totals, reasons, quality, who confirmed and when, the demo label, and the RMS sync status.
8. **Simple but complete pages:**
   - Current inventory (`/api/inventory`), clearly labelled "Accepted through Qi, not the RMS stock balance".
   - Delivery history (`/api/deliveries` with filters).
   - Vendor management (list, add, edit).
   - Product catalogue (list, add, edit aliases and conversions).
   - Rejected goods (`/api/rejected`).
   - Reports and analytics (`/api/reports`): acceptance rate by vendor, a daily accepted vs rejected bar chart in plain SVG or CSS, rejection reasons, quality counts, and AI latency from `ai_runs`.
   - AI model settings (`/api/ai/status`): per service, enable/disable, load/unload, device, median and last inference time, and system RAM and CPU.
   - Audit log (`/api/audit`).
   - A short "Users" page explaining that login is switched off for now.

## Backend work allowed

- Fix bugs you find. If the dashboard truly needs a small endpoint, add it and document it.
- Add `backend/tests/` with pytest, mocking the AI services, covering:
  - the voice command parser: decimals, number words, Indian-English words like "aloo" and "do", "reject 2 kg of potatoes", "confirm cucumber", and refusing "confirm all";
  - comparison rules: missing, extra, short, over, unit conversion;
  - confirmation checks;
  - duplicate submission (same Idempotency-Key, double confirm);
  - a duplicate receipt number from the same vendor;
  - duplicate photo upload;
  - the receipt parser on a few Markdown table strings;
  - a full receiving flow through the API using FastAPI's TestClient, with `QI_DATA_DIR` set to a temporary folder.

  The backend runs without torch or OpenVINO. It needs `fastapi uvicorn pillow numpy opencv-python-headless psutil python-multipart pytest httpx`.
- Add `Start-Qi.cmd` (Windows one-click: build the frontend if `dist` is missing, then start uvicorn on 127.0.0.1:8800 and open the browser), `.env.example` and `docs/` files: architecture, model setup, test report, and an AWS/EC2 deployment plan as text. Keep `HANDOVER-2026-12-08.md` up to date.

## When you finish

- Run `npm run build`, `npx tsc --noEmit` and `pytest`. Report the real results.
- Start the server without models and exercise the flow in a browser if you can:
  1. Start the demo delivery.
  2. Analyse the photo, which should show a clear "not available" message in the cloud.
  3. Add lines manually.
  4. Enter quantities and decisions.
  5. Confirm.
  6. Open the GRN.
- Take screenshots at desktop and mobile widths if possible.
- Return the whole project as a zip, or as a branch, and list what is done, what is untested, and what needs the user's laptop (the real AI runs).
