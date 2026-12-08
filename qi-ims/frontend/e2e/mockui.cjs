// UI test only: injects a MOCKED analysis into the delivery JSON to exercise boxes + Check dialog rendering.
const { chromium } = require('playwright');
const BASE = process.env.QI_BASE || 'http://127.0.0.1:8800';
(async () => {
  const b = await chromium.launch(); const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } });
  await ctx.addInitScript(() => localStorage.setItem('qi.user', 'UI test'));
  const page = await ctx.newPage(); const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const d = await (await fetch(BASE + '/api/demo/delivery', { method: 'POST' })).json();
  const pid = d.photos[0].id;
  const q = (s, tiles) => ({ status: s, reasons: ['mock reason'], defects: s === 'good' ? [] : ['bruising'], note: 'Visible appearance only.', method: 'mock',
    tiles, suspicious: tiles.filter(t => t.flagged) });
  const tile = (x, y, f) => ({ box: [x, y, 0.4, 0.4], good: 0.5, worst: 'bruised', worst_share: 0.6, flagged: f });
  const regions = [
    { n: 1, box: [0.06, 0.34, 0.15, 0.2], label: 'crate', det_score: 0.9, identity: { key: 'tomato', name: 'Tomato', p: 0.9, margin: 0.8, status: 'identified', top: [{ key: 'tomato', name: 'Tomato', p: 0.9 }, { key: 'bell pepper', name: 'Bell pepper', p: 0.05 }, { key: 'onion', name: 'Onion', p: 0.02 }] }, quality: q('good', [tile(0, 0, false)]), possible_duplicate_of: null },
    { n: 2, box: [0.45, 0.33, 0.13, 0.2], label: 'crate', det_score: 0.8, identity: { key: 'cauliflower', name: 'Cauliflower', p: 0.4, margin: 0.1, status: 'uncertain', top: [{ key: 'cauliflower', name: 'Cauliflower', p: 0.4 }, { key: 'broccoli', name: 'Broccoli', p: 0.3 }, { key: 'cabbage', name: 'Cabbage', p: 0.2 }] }, quality: q('mixed', [tile(0.1, 0.1, true), tile(0.5, 0.5, false)]), possible_duplicate_of: null },
    { n: 3, box: [0.7, 0.4, 0.14, 0.2], label: 'crate', det_score: 0.8, identity: { key: 'tomato', name: 'Tomato', p: 0.9, margin: 0.8, status: 'identified', top: [] }, quality: q('good', []), possible_duplicate_of: { photo_id: pid, n: 1 } },
  ];
  await page.route(/\/api\/deliveries\/[0-9a-f]+$/, async route => {
    const res = await route.fetch(); const j = await res.json();
    j.photos[0].analysis = { image_check: j.photos[0].image_check, regions, how: 'containers', stages: { detect: { ok: true }, identify: { ok: true } }, total_ms: 0 };
    j.lines = [{ id: 999, delivery_id: j.id, product_key: 'cauliflower', name: 'Cauliflower', unit: 'kg', billed_qty: null, billed_unit: null, billed_price: null, billed_text: null, received_qty: null, accepted_qty: null, rejected_qty: null, reject_reason: null, quality: 'mixed', quality_detail: null, identity: 'suggested', decision: 'pending', source: 'detection', position: 1, evidence: [{ photo_id: pid, n: 2, box: regions[1].box, quality: 'mixed', identity_status: 'uncertain', p: 0.4, duplicate_of: null }] }];
    await route.fulfill({ response: res, json: j });
  });
  await page.goto(BASE + '/deliveries/' + d.id);
  await page.locator('.box').first().waitFor();
  console.log('boxes:', await page.locator('.box').evaluateAll(bs => bs.map(b => b.className + ' :: ' + b.getAttribute('aria-label'))));
  console.log('dup text:', await page.getByText('possibly the same crate as photo 1 #1').count());
  await page.locator('.box').nth(1).click();
  await page.getByText('Check it: photo 1, #2').waitFor();
  console.log('suggestions:', await page.locator('.suggest-btn').allInnerTexts());
  console.log('tiles drawn:', await page.locator('.modal .tile').count());
  await page.screenshot({ path: require('path').join(require('os').tmpdir(), 'mock-check.png') });
  await page.keyboard.press('Escape');
  await page.screenshot({ path: require('path').join(require('os').tmpdir(), 'mock-boxes.png'), fullPage: true });
  console.log('thumbs:', await page.locator('.thumb').count(), 'errors:', errors);
  await b.close();
})().catch(e => { console.error('FAILED', e.message); process.exit(1); });
