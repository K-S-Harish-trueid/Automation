# Test report — 8 December 2026 (cloud session, no AI models, no GPU)

Everything below was run in a Linux cloud container (Python 3.13, Node 22, Chromium via Playwright).
**No AI model was available**, so no detection, identification, quality, OCR or voice accuracy or speed was measured
here. Those need the laptop. No figures are estimated.

## Automated checks

| Check | Command | Result |
|---|---|---|
| Backend tests | `cd backend && python -m pytest -q` | **51 passed**, 0 failed (2 deprecation warnings: FastAPI `on_event`) |
| Type check | `cd frontend && npx tsc --noEmit -p tsconfig.app.json` (and `npx tsc --noEmit`) | exit 0, no errors |
| Production build | `cd frontend && npm run build` | built; JS 358 kB (108 kB gzip), CSS 19.6 kB |
| Lint | `npx oxlint src` | 0 errors, 5 warnings (fast-refresh export style, `Date.now` in a progress timer, setState in the data hook) |

### What the 51 tests cover (`backend/tests/`, AI services mocked where needed)

- `test_voice_commands.py` (21): digits and decimals ("15.5", "12,5"), number words ("fifteen point five", "two and a
  half", "twenty one"), grams → kg, "change carrot quantity to 8 kg", aliases (capsicum), Indian-English words
  ("aloo do kilo", "pyaz paanch kilo", "tamatar das kg"), English "do"/"a" kept as words, "reject 2 kg of potatoes",
  "confirm cucumber", refusing "confirm all" / "approve the delivery" / "reject everything", unclear items, unit not heard.
- `test_rules.py` (12): unit conversion (crate, g, unknown unit), ok / short / over with tolerance, missing, extra,
  pending, unit_unknown, unidentified, quality status, summary counts, every confirmation check, missing item rejected
  with a reason, receipt arithmetic, decision derivation.
- `test_receipt_parse.py` (5): English Markdown table with header, Arabic Markdown table with Arabic digits, HTML table
  on one line, wrong row arithmetic flagged, OCR dot slip matched by letter skeleton, unknown name sent to review.
- `test_api_flow.py` (13) with FastAPI TestClient and a temporary `QI_DATA_DIR`:
  - without models: analyse → 503 and nothing stored; receipt upload → image kept + `ocr_error`; transcribe → 503;
  - full flow with **mocked** vision output: two photos, analyse both, second photo's crates marked as possible
    duplicates (no new lines), identities confirmed, weights, accept / partial (over-received refused), reason
    required, voice proposal applied (one line) and whole-delivery voice action refused, confirm blocked with problems
    (422) then confirmed, GRN totals, RMS stub ledger content, inventory, rejected, reports, audit user names, delivery
    read-only afterwards;
  - duplicates: same Idempotency-Key → same GRN; double confirm without key → same GRN; key reused for another
    delivery → 409; same receipt number from the same vendor → 409 (case-insensitive), allowed for another vendor;
    same photo twice → 409; same receipt image → warning;
  - receipt flow with **mocked** OCR text: receipt number read, 2 crates = 40 kg → ok, short, missing, extra;
  - bad input: negative / non-numeric quantity, unknown quality, duplicate product line, non-image upload, bad mode.

Mocks are used only inside these tests. The dashboard never shows mocked results.

## Browser walk-through (server started without models)

Run with Playwright/Chromium against `uvicorn` on 127.0.0.1:8800 serving `frontend/dist`:

1. Name dialog → Overview (1440 px).
2. New delivery → **Try the demo delivery** (fictional vendor, photo labelled "Illustrative: AI-generated video frame").
3. **Analyse photo** → amber message: "Not available: Photo analysis is not available: Crate & product detection
   (Grounding DINO) is not available: …; Vegetable identification & freshness (SigLIP2) is not available: …".
4. Added Tomato, Cucumber, Onion by hand; entered kg; set quality by hand; Accept / Partial (6 of 8.5 kg, reason) /
   Reject (reason).
5. Typed voice: "Onion fifteen point five kilo, confirm all, banana 3 kg" → one proposal (Onion 15.5 kg, applied),
   "confirm all" refused in plain words, "banana 3 kg" not understood.
6. Confirm goods received (enabled only when the problem list was empty) → GRN-20261208-001 page, RMS sync "Sent"
   (stub), print view.
7. Receive with a receipt: uploaded `samples/al-safa-invoice.png` → "Receipt reader not available: Nuqta-Arabic-OCR-0.8B
   not found …"; typed receipt number and lines (2 crate tomato, 25 kg potato, 10 kg carrot); comparison showed
   Tomato **Short** (40 billed, 38 received), Potato **OK**, Carrot **Pending**.
8. All other pages opened at 1440, 820 and 390 px: no page wider than the screen, no console errors other than the
   expected 503 from step 3. Vendor add and catalogue conversion edit saved.

Screenshots: `docs/screenshots/` (01–11 flow, 20-* pages). Scripts: `frontend/e2e/`.

Bugs found by these runs and fixed: fake whole-photo line on analyse without models; voice decimals split at the dot;
"do kilo" not understood; RMS flush status overwritten by HTTP code; HTML one-line table total; layout of product
lines and photo legend.

## Not tested here (needs the laptop)

- Any real model run: Grounding DINO boxes, SigLIP2 identification and quality, Qwen3-VL, Nuqta OCR, Whisper — accuracy,
  latency, RAM/NPU/GPU memory.
- The "Check it" dialog and box overlay with **real** analysis output. Their rendering was checked only by
  `frontend/e2e/mockui.js`, which injects a mocked analysis into the API reply: 3 boxes drawn with the right classes
  (green identified+good, amber uncertain, grey dashed possible duplicate with "possibly the same crate as photo 1 #1"),
  dialog with top 3 suggestions, product selector, quality reasons, 1 suspicious tile on the crop, evidence thumbnail;
  no page errors. Saving from the dialog against real lines was not exercised with real model output.
- Microphone recording (MediaRecorder) end to end — needs Whisper and a microphone; browsers allow the mic only on
  https or 127.0.0.1.
- Camera capture on a real phone or tablet; printing on paper; `Start-Qi.cmd` on Windows (written, not run here).
- Concurrency under several simultaneous users (the design uses BEGIN IMMEDIATE; no load test was run).
