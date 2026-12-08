const { chromium } = require('playwright');
const OUT = require('path').join(__dirname, '..', '..', 'docs', 'screenshots') + '/';
const BASE = process.env.QI_BASE || 'http://127.0.0.1:8800';
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
  const shot = async (name, full = true) => { await page.screenshot({ path: OUT + name + '.png', fullPage: full }); console.log('shot', name); };

  await page.goto(BASE + '/');
  await page.getByLabel('Your name').fill('Asha (test)');
  await page.getByRole('button', { name: 'Continue' }).click();
  await page.getByText('GRNs today').waitFor();
  await shot('01-overview-1440');

  await page.goto(BASE + '/new');
  await page.getByRole('button', { name: 'Try the demo delivery' }).click();
  await page.waitForURL(/\/deliveries\//);
  await page.getByRole('button', { name: 'Analyse photo' }).click();
  await page.getByText('Photo analysis is not available').waitFor({ timeout: 30000 });
  console.log('analyse message:', (await page.locator('.alert').filter({ hasText: 'Photo analysis' }).innerText()).replace(/\n/g, ' '));
  await shot('02-receive-analyse-unavailable-1440');

  // add lines by hand
  for (const name of ['Tomato', 'Cucumber', 'Onion']) {
    await page.getByLabel('Add a product').selectOption({ label: name });
    await page.getByRole('button', { name: 'Add product' }).click();
    await page.locator('.line', { hasText: name }).waitFor();
  }
  const line = n => page.locator('.line', { hasText: n });
  const setKg = async (n, v) => {
    const i = line(n).getByLabel(`Received kg of ${n}`);
    await i.fill(String(v)); await i.press('Enter');
    await page.waitForResponse(r => r.url().includes('/api/lines/') && r.request().method() === 'PATCH');
  };
  const setQ = async (n, q) => {
    const p = page.waitForResponse(r => r.url().includes('/api/lines/'));
    await line(n).getByLabel(`Quality of ${n}`).selectOption(q); await p;
  };
  await setKg('Tomato', 10); await setQ('Tomato', 'good');
  await line('Tomato').getByRole('button', { name: 'Accept' }).click();
  await line('Tomato').getByText('Accepted: 10 kg accepted').waitFor();

  await setKg('Cucumber', 8.5); await setQ('Cucumber', 'mixed');
  await line('Cucumber').getByRole('button', { name: 'Partial' }).click();
  await page.getByLabel('Accepted kg').fill('6');
  await page.getByLabel('Reason for rejecting the rest').fill('soft and bruised');
  await page.getByRole('button', { name: 'Save' }).click();
  await line('Cucumber').getByText('Partial: 6 kg accepted').waitFor();

  // voice box (typed): set onion, refuse "confirm all", unclear
  await page.getByLabel('Voice or typed command').fill('Onion fifteen point five kilo, confirm all, banana 3 kg');
  await page.getByRole('button', { name: 'Read it' }).click();
  await page.getByText('Onion: received 15.5 kg').waitFor();
  await shot('03-voice-proposals-1440');
  await page.locator('.proposal', { hasText: 'Onion' }).getByRole('button', { name: 'Apply' }).click();
  await page.locator('.proposal', { hasText: 'Onion' }).getByRole('button', { name: 'Applied' }).waitFor();
  await line('Onion').getByLabel('Received kg of Onion').evaluate(e => e.value).then(v => console.log('onion received after voice:', v));
  await setQ('Onion', 'good');
  await line('Onion').getByRole('button', { name: 'Reject' }).click();
  await page.getByLabel('Reason for rejecting it').fill('wrong variety');
  await page.getByRole('button', { name: 'Save' }).click();
  await line('Onion').getByText('Rejected: 0 kg accepted').waitFor();

  console.log('problems before identity:', await page.locator('.confirm-card').innerText().then(t => t.split('\n').slice(0, 8).join(' | ')));
  const btn = page.getByRole('button', { name: 'Confirm goods received' });
  console.log('confirm disabled:', await btn.isDisabled());
  await shot('04-receive-ready-1440');

  await btn.click();
  await page.waitForURL(/\/grns\//);
  await page.getByText('Goods Received Note').first().waitFor();
  await page.getByText('RMS sync').waitFor();
  console.log('GRN url:', page.url());
  await shot('05-grn-1440');
  await page.emulateMedia({ media: 'print' }); await shot('06-grn-print-view'); await page.emulateMedia({ media: 'screen' });
  const grnUrl = page.url();

  for (const [w, h] of [[820, 1180], [390, 844]]) {
    await page.setViewportSize({ width: w, height: h });
    for (const [p, n] of [['/', 'overview'], [grnUrl.replace(BASE, ''), 'grn']]) {
      await page.goto(BASE + p); await page.waitForLoadState('networkidle'); await shot(`07-${n}-${w}`);
    }
    const sw = await page.evaluate(() => document.documentElement.scrollWidth);
    console.log(`width ${w}: scrollWidth ${sw}`);
  }
  // drawer on phone
  await page.getByRole('button', { name: 'Open menu' }).click();
  await page.waitForTimeout(300);
  await shot('08-drawer-390', false);
  console.log('errors:', errors);
  await browser.close();
})().catch(e => { console.error('FAILED', e.message); process.exit(1); });
