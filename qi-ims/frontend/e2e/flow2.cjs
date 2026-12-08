const { chromium } = require('playwright');
const OUT = require('path').join(__dirname, '..', '..', 'docs', 'screenshots') + '/';
const BASE = process.env.QI_BASE || 'http://127.0.0.1:8800';
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await ctx.addInitScript(() => localStorage.setItem('qi.user', 'Ravi (test)'));
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push(page.url() + ' console: ' + m.text()); });
  const shot = async (name) => { await page.screenshot({ path: OUT + name + '.png', fullPage: true }); console.log('shot', name); };

  await page.goto(BASE + '/new?mode=receipt');
  await page.getByLabel('Vendor').selectOption({ label: 'Al-Safa Vegetables (demo)' });
  await page.getByRole('button', { name: 'Start receiving' }).click();
  await page.waitForURL(/\/deliveries\//);
  await page.locator('input[type=file][capture]').first().setInputFiles(require('path').join(__dirname, '..', '..', 'samples', 'al-safa-invoice.png'));
  await page.getByText('Receipt reader not available').waitFor({ timeout: 30000 });
  console.log('ocr message:', (await page.locator('.alert', { hasText: 'Receipt reader' }).innerText()).replace(/\n/g, ' '));
  await page.getByLabel('Receipt number').fill('INV-1001'); await page.getByLabel('Receipt number').press('Enter');
  await page.waitForResponse(r => r.url().includes('/api/deliveries/') && r.request().method() === 'PATCH');
  // billed lines by hand
  for (const [name, qty, unit] of [['Tomato', 2, 'crate'], ['Potato', 25, 'kg'], ['Carrot', 10, 'kg']]) {
    await page.getByLabel('Add receipt line').selectOption({ label: name });
    await page.getByRole('button', { name: 'Add line' }).click();
    const row = page.locator('table.billed tbody tr').filter({ has: page.locator(`select[aria-label="Product"] option:checked:text-is("${name}")`) });
    await row.waitFor();
    const resp = page.waitForResponse(r => r.url().includes('/api/lines/'));
    await row.getByLabel('Billed quantity').fill(String(qty)); await row.getByLabel('Billed quantity').press('Enter'); await resp;
    if (unit !== 'kg') { const r2 = page.waitForResponse(r => r.url().includes('/api/lines/')); await row.getByLabel('Billed unit').selectOption(unit); await r2; }
  }
  // received: tomato 38 (billed 2 crates = 40 kg -> short), potato 25 ok, carrot nothing -> missing
  const line = n => page.locator('.line', { hasText: n });
  for (const [n, v] of [['Tomato', 38], ['Potato', 25]]) {
    const i = line(n).getByLabel(`Received kg of ${n}`);
    const resp = page.waitForResponse(r => r.url().includes('/api/lines/'));
    await i.fill(String(v)); await i.press('Enter'); await resp;
  }
  await page.locator('.comp').waitFor();
  console.log('comparison:', (await page.locator('.comp tbody').innerText()).replace(/\t/g, ' | ').replace(/\n/g, ' // '));
  await shot('10-receive-with-receipt-1440');
  await page.goto(page.url() + '/comparison');
  await page.locator('.comp').waitFor();
  await shot('11-comparison-1440');

  const pages = ['/inventory', '/history', '/rejected', '/reports', '/vendors', '/catalogue', '/ai', '/audit', '/users', '/grns', '/comparison'];
  for (const w of [1440, 820, 390]) {
    await page.setViewportSize({ width: w, height: 900 });
    for (const p of pages) {
      await page.goto(BASE + p); await page.waitForLoadState('networkidle');
      const sw = await page.evaluate(() => document.documentElement.scrollWidth);
      if (sw > w) console.log(`OVERFLOW ${p} @${w}: ${sw}`);
      if (w === 1440 || p === '/reports' || p === '/ai') await shot(`20${p.replace('/', '-')}-${w}`);
    }
    // receive screen at this width
    await page.goto(BASE + '/history'); await page.waitForLoadState('networkidle');
  }
  // catalogue edit dialog and vendor add
  await page.setViewportSize({ width: 820, height: 1000 });
  await page.goto(BASE + '/vendors');
  await page.getByRole('button', { name: 'Add vendor' }).click();
  await page.getByLabel('Name').fill('Test Farm (added in test)');
  await page.getByRole('button', { name: 'Save' }).click();
  await page.getByText('Test Farm (added in test)').waitFor();
  await page.goto(BASE + '/catalogue');
  await page.locator('tr', { hasText: 'Okra' }).getByRole('button', { name: 'Edit' }).click();
  await page.getByLabel('Approved conversions to kg').fill('crate=12, box=5');
  await page.getByRole('button', { name: 'Save' }).click();
  await page.locator('tr', { hasText: 'Okra' }).getByText('crate=12, box=5').waitFor();
  console.log('vendor add + catalogue edit ok');
  console.log('errors:', errors);
  await browser.close();
})().catch(e => { console.error('FAILED', e.message); process.exit(1); });
