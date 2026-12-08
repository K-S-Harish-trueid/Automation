# Browser walk-throughs (Playwright)

Start the server on 127.0.0.1:8800 with an empty `QI_DATA_DIR`, then from `frontend/`:

    node e2e/flow.cjs     # demo delivery, analyse (not available without models), manual lines, voice, confirm, GRN, 3 widths
    node e2e/flow2.cjs    # receipt delivery without OCR, manual receipt entry, comparison, every page at 1440/820/390
    node e2e/mockui.cjs   # UI test only: MOCKED analysis injected into the API reply to check boxes and the Check it dialog

Screenshots from flow.cjs and flow2.js go to `docs/screenshots/`. mockui.js writes to the temp folder only, because its
analysis is fake and must not be presented as a real result. Needs `npm i -D playwright` (or a global Playwright).
