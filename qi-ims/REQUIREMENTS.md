# Requirements: Inventory Management System powered by Qi

## Decisions the user made after the original request (8 Dec 2026). These override the request below.

1. Do not add PostgreSQL or build a separate production inventory database. The immediate goal is AI-powered vendor supply validation, not replacing the existing RMS inventory system. Use SQLite or JSON for temporary local storage. Keep the backend ready for future integration with the RMS through APIs.
2. Focus on Nuqta OCR, vegetable detection, classification, quality inspection, voice entry and receipt comparison. Prioritise AI accuracy, inference performance and a fully working dashboard. Avoid unnecessary infrastructure.
3. Build for the user's laptop for now: Intel Core Ultra 7 258V, Intel Arc 140V GPU, NPU, OpenVINO, 32 GB RAM, Windows. The EC2 GPU server comes later.
4. Login is not required for now.
5. A first dashboard is wanted quickly; show a roadmap.

## Reference workflow (from the product video, `system-c-product-video-v1.mp4`; do not reuse its "System C" name or logo)

- **Receive without a receipt:**
  - A delivery photo shows several crates with numbered green boxes.
  - Uncertain items get an amber "Check it" box.
  - A "Products found" list on the right shows each product as a row.
  - Clicking a box opens a panel with top suggestions (for example Broccoli / Cauliflower / Cabbage), quantity, unit, price, and an optional scale weight. A button confirms the product.
  - A "Goods received" table lists the confirmed items.
- **Verify against a receipt:**
  - The delivery photo is on the left, and "What the vendor says was delivered" (the receipt read, editable lines) is on the right.
  - Below it, "Receipt vs. photo, line by line": a status per line (Verified / Check it / Mismatch) with a reason, plus a red banner when a claimed item is not in the photo.
- **Speak it. Tally it.** Say what was delivered ("Five kilos tomatoes, three cabbages, four kilos cucumbers"). The heard text becomes editable lines and is compared with the photo.

## Original request (abridged; full text in the user's first message of the 8 Dec session)

- **Branding:** Inventory Management System powered by Qi, solution number 6 in the portfolio. Clean white and green dashboard for desktop, tablet and mobile.
- **Stack:**
  - Frontend: React + TypeScript + Vite.
  - Backend: FastAPI.
  - The PostgreSQL in the original request is superseded by decision 1.
- **Models:**

  | Task | Model |
  |---|---|
  | Receipt reading | Nuqta OCR (mandatory; not PaddleOCR, and Qwen is not the primary reader) |
  | Detection | Grounding DINO |
  | Identification | SigLIP2 plus the existing classifier |
  | Quality | SigLIP2 plus Qwen VLM |
  | Voice | Whisper |
  | Receipt structuring | Rules first; a small LLM only if necessary |

  Use the best existing benchmarked variants.
- **Without a receipt:**
  1. Select the vendor.
  2. Capture or upload photos, more than one per delivery, without counting the same crate twice.
  3. Detect crates and products, and draw accurate clickable boxes.
  4. Identify each item and inspect its quality, sending uncertain items to manual review.
  5. Enter quantities by voice, keyboard or scale.
  6. Accept, partially accept or reject.
  7. Produce the GRN, update inventory (via the RMS) and save the transaction.
- **With a receipt:**
  1. Capture the receipt and read it with Nuqta, extracting the vendor, number, date, items, quantities, units and prices.
  2. Show the original receipt next to editable entries.
  3. Photograph the goods and run detection, identification and quality.
  4. Compare against the receipt and highlight missing items, extra items, quantity mismatches and quality issues.
  5. Allow corrections and partial acceptance.
  6. Confirm and produce the GRN.

  Comparisons use deterministic rules.
- **Quality:**
  - Pipeline: detect and crop, check blur, lighting and resolution, run the freshness classifier, then use Qwen where useful.
  - It must find mould, rot, discolouration, bruising, cracks, damage and shrivelling, and handle mixed-quality crates.
  - Highlight suspicious regions when localisation is reliable, and answer "uncertain" when the evidence is insufficient.
  - Statuses: Good, Damaged, Rotten, Mixed quality, Uncertain, Image insufficient.
  - Never claim firmness, internal freshness or food safety from a photo.
  - Benchmark on real delivery photos.
- **Voice (Whisper):**
  - Example commands: "Tomato 10 kilograms", "Onion 15 kilograms", "Reject 2 kilograms of potatoes", "Change carrot quantity to 8 kilograms", "Confirm cucumber".
  - Handle Indian accents and decimals.
  - Show the recognised text and the proposed changes before applying them.
  - Voice must never approve a whole delivery.
- **Pages:**
  - Overview
  - New delivery
  - Receive without receipt
  - Receive with receipt
  - Product detection and verification
  - Quality inspection
  - Receipt comparison
  - Goods Received Note
  - Current inventory
  - Delivery history
  - Vendor management
  - Product catalogue
  - Rejected goods
  - Reports and analytics
  - AI model settings
  - User management
  - Audit logs

  Each page needs loading, empty, processing, offline and error states.
- **Performance:**
  - Lazy loading and configurable unloading; models reused between requests.
  - Measure VRAM, CPU, RAM and latency.
  - A controlled inference queue, with no GPU out-of-memory crashes.
  - AI kept separate from business logic.
  - Configurable model paths and endpoints, with each service switchable on or off.
  - Ready for AWS later, with no unnecessary microservices.
- **Testing:**
  - Detection and identification.
  - Good vs damaged vs rotten.
  - Mixed crates.
  - Unknown vegetables.
  - Blurry and low-light photos.
  - Several crates of the same product.
  - Printed and handwritten receipts, OCR accuracy and name normalisation.
  - Quantity mismatches.
  - Voice.
  - Duplicate delivery prevention.
  - Database consistency.
  - Mobile layout.
  - Concurrency.
  - End-to-end workflows.

  Report measured results only, and never estimate kg from a photo.
- **Security and reliability:**
  - Authentication and roles (deferred by decision 4).
  - Audit log.
  - Safe uploads.
  - Migrations.
  - Transactional updates.
  - Duplicate-submission protection.
  - Secret management.
  - Backup and recovery notes.
- **Deliverables:**
  - Working source code.
  - Windows one-click start.
  - Model setup instructions.
  - `.env` example.
  - Database migrations.
  - Architecture document.
  - AI benchmark report.
  - End-to-end test report.
  - Screenshots.
  - Feature list.
  - Limitations list.
  - AWS deployment plan.
