/**
 * Browser end-to-end check of the UI against the real API.
 *
 * Needs a running stack with an EMPTY database (the first sign-up becomes the
 * Admin), then: node frontend/e2e/real-api.cjs
 *
 * BASE   app URL (default http://127.0.0.1:8000, a Django dev server).
 *        For the kind cluster use BASE=https://127.0.0.1.
 * INSECURE_LOCAL_TLS=1  accept the local CA's certificate without installing
 *        it. Only honoured for loopback addresses; `make smoke` already
 *        verifies that certificate against the CA.
 * DSF=2  retina screenshots, written to OUT (default /tmp/athena-e2e).
 *
 * Fails on any uncaught page error and any 5xx from the API.
 */
const { chromium } = require('playwright');
const assert = require('assert');
(async () => {
  const browser = await chromium.launch();
  const base = (process.env.BASE || 'http://127.0.0.1:8000').replace(/\/$/, '');
  const host = new URL(base).hostname;
  const ignoreHTTPSErrors = process.env.INSECURE_LOCAL_TLS === '1' && ['127.0.0.1', 'localhost', '[::1]'].includes(host);
  if (process.env.INSECURE_LOCAL_TLS === '1' && !ignoreHTTPSErrors) throw new Error('INSECURE_LOCAL_TLS is only allowed for loopback hosts');
  const ctxOpts = { ignoreHTTPSErrors };
  const out = process.env.OUT || '/tmp/athena-e2e';
  require('fs').mkdirSync(out, { recursive: true });
  const dsf = Number(process.env.DSF || 1);
  const ctx = await browser.newContext({ ...ctxOpts, viewport: { width: 1360, height: 860 }, deviceScaleFactor: dsf });
  const page = await ctx.newPage();
  const errors = [];
  const bad = [];
  const fatal = [];
  page.on('pageerror', e => { errors.push(String(e)); fatal.push(String(e)); });
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('response', r => { if (r.url().includes('/api/') && r.status() >= 400) bad.push(`${r.request().method()} ${r.url()} ${r.status()}`); if (r.url().includes('/api/') && r.status() >= 500) fatal.push(`${r.url()} ${r.status()}`); });
  const step = async (name, fn) => { process.stdout.write(name + '... '); await fn(); console.log('ok'); };

  await step('signed-out redirect', async () => {
    await page.goto(base + '/cases');
    await page.waitForURL(/\/login\?next=%2Fcases/);
    await page.screenshot({ path: `${out}/01-login.png` });
  });
  await step('signup first user = admin', async () => {
    await page.click('text=Create an account');
    await page.fill('input[name=name]', 'Avery Admin');
    await page.fill('input[name=email]', 'avery@athena.test');
    await page.fill('input[name=new-password]', 'Clinical-Review-2026');
    await page.fill('input[name=confirm-password]', 'Clinical-Review-2026');
    await page.click('button[type=submit]');
    await page.waitForSelector('text=Welcome back, Avery');
    await page.waitForSelector('text=Permissions');
    // The top nav has no project dropdown; the left nav's Projects link is the way in.
    assert.strictEqual(await page.locator('header.top-nav select').count(), 0);
  });
  await step('wrong-password message from API', async () => {
    const c2 = await browser.newContext(ctxOpts); const p2 = await c2.newPage();
    await p2.goto(base + '/login');
    await p2.fill('input[name=email]', 'avery@athena.test');
    await p2.fill('input[name=password]', 'wrong-password-123');
    await p2.click('button[type=submit]');
    await p2.waitForSelector('[role=alert]');
    console.log('[' + (await p2.textContent('[role=alert]')).trim() + '] ');
    await c2.close();
  });
  await step('create workflow + steps', async () => {
    await page.click('text=Tags & review steps');
    await page.fill('input[name=""] >> nth=0', '').catch(() => {});
    await page.getByLabel(/^Name/).fill('Review');
    await page.getByRole('button', { name: 'Create' }).click();
    await page.getByRole('heading', { name: /Review/ }).waitFor();
    for (const s of ['Triage', 'Clinical review', 'Approved']) {
      await page.getByLabel('New step').fill(s);
      await page.getByRole('button', { name: 'Add' }).first().click();
      await page.getByLabel(`Name for ${s}`).waitFor();
    }
    const order = await page.locator('.tag-rows').first().locator('input.input--small').evaluateAll((els) => els.map((e) => e.value));
    assert.deepStrictEqual(order, ['Triage', 'Clinical review', 'Approved']);
    await page.getByLabel('New free tag').fill('Urgent');
    await page.getByRole('button', { name: 'Add' }).last().click();
    await page.getByLabel('Name for Urgent').waitFor();
    // The last step is the approval: always Admin-only. Other steps are the Admin's choice.
    const gate = (name) => page.getByRole('checkbox', { name: `Only Admins move cases to ${name}` });
    assert.ok(await gate('Approved').isChecked());
    assert.ok(await gate('Approved').isDisabled());
    await gate('Clinical review').click();
    await page.waitForFunction(() => document.querySelector('input[aria-label="Only Admins move cases to Clinical review"]')?.checked === true);
    await page.screenshot({ path: `${out}/08-tags.png`, fullPage: true });
    // ...and can be changed again at any time.
    await gate('Clinical review').click();
    await page.waitForFunction(() => document.querySelector('input[aria-label="Only Admins move cases to Clinical review"]')?.checked === false);
  });
  await step('custom field', async () => {
    await page.click('text=Custom fields');
    await page.locator('.new-field').getByLabel(/^Label/).fill('Priority');
    await page.getByLabel('Type', { exact: true }).selectOption('choice');
    await page.locator('.new-field').getByLabel('Options (one per line)').fill('Low\nMedium\nHigh');
    await page.getByRole('button', { name: 'Add field' }).click();
    await page.waitForSelector('.field-rows >> text=priority');
    await page.locator('.new-field').getByLabel(/^Label/).fill('Dose (mg)');
    await page.getByLabel('Type', { exact: true }).selectOption('number');
    await page.getByRole('button', { name: 'Add field' }).click();
    await page.waitForSelector('.field-rows >> text=dose_mg');
    await page.screenshot({ path: `${out}/09-fields.png`, fullPage: true });
  });
  await step('project', async () => {
    await page.click('nav >> text=Projects');
    await page.click('text=New project');
    await page.getByLabel(/^Name/).fill('Cardiology');
    await page.getByLabel('Description').fill('Cardiac pharmacogenomic reviews.');
    // Every project runs on a review workflow; its steps become the board's lanes.
    await page.getByLabel(/^Review workflow/).selectOption({ label: 'Review (Triage → Clinical review → Approved)' });
    await page.getByRole('button', { name: 'Create project' }).click();
    await page.getByRole('heading', { name: 'Cardiology' }).waitFor();
    for (const lane of ['Triage', 'Clinical review', 'Approved']) await page.getByRole('region', { name: lane }).waitFor();
  });
  let caseUrl;
  await step('create case', async () => {
    await page.getByRole('link', { name: 'Create case here' }).click();
    await page.getByLabel(/^Title/).fill('Warfarin dosing review');
    await page.getByLabel('Description').fill('CYP2C9/VKORC1 result needs a dosing recommendation.');
    await page.getByLabel('Assignee').selectOption({ label: 'Avery Admin' });
    await page.getByLabel('Review').selectOption({ label: 'Triage' });
    await page.getByLabel('Priority').selectOption('High');
    await page.getByLabel('Dose (mg)').fill('2.50');
    await page.locator('label.checkbox', { hasText: 'Urgent' }).click();
    await page.screenshot({ path: `${out}/10-create-case.png`, fullPage: true });
    await page.getByRole('button', { name: 'Create case' }).click();
    await page.getByRole('heading', { name: 'Warfarin dosing review' }).waitFor();
    caseUrl = page.url();
    assert.match(caseUrl, /\/cases\/C[0-9A-Z]{10}$/);
    await page.waitForSelector('dd >> text=2.5');
  });
  await step('second case + dashboard', async () => {
    await page.click('nav >> text=+ Create case');
    await page.getByLabel(/^Title/).fill('Clopidogrel response check');
    await page.getByLabel('Description').fill('CYP2C19 poor metaboliser flagged; warfarin interaction noted.');
    await page.getByLabel('Assignee').selectOption({ label: 'Avery Admin' });
    await page.getByRole('button', { name: 'Create case' }).click();
    await page.getByRole('heading', { name: 'Clopidogrel response check' }).waitFor();
    await page.click('a[aria-label^="Athena"]');
    await page.waitForSelector('table >> text=Warfarin dosing review');
    await page.screenshot({ path: `${out}/02-dashboard.png` });
  });
  await step('live search by text and id', async () => {
    const box = page.getByRole('combobox', { name: 'Search cases' });
    await box.fill('warf');
    await page.waitForSelector('[role=listbox] >> text=Clopidogrel');
    await page.waitForSelector('[role=listbox] >> text=Warfarin dosing');
    await page.screenshot({ path: `${out}/03-search.png` });
    const id = caseUrl.split('/').pop();
    await box.fill(id.slice(0, 5));
    await page.waitForSelector(`[role=listbox] >> text=${id}`);
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    await page.waitForURL(caseUrl);
  });
  await step('update case (next step) + history', async () => {
    await page.getByRole('link', { name: 'Update case' }).click();
    await page.getByLabel('Review').selectOption({ label: 'Clinical review' });
    await page.getByLabel(/^Title/).fill('Warfarin dosing review (urgent)');
    await page.getByRole('button', { name: 'Save changes' }).click();
    await page.getByRole('heading', { name: 'Warfarin dosing review (urgent)' }).waitFor();
    await page.waitForSelector('.history >> text=updated');
    await page.screenshot({ path: `${out}/04-case.png`, fullPage: true });
  });
  await step('stale version conflict', async () => {
    await page.getByRole('link', { name: 'Update case' }).click();
    await page.getByLabel(/^Title/).waitFor();
    // Someone else saves in a second tab.
    const p2 = await ctx.newPage();
    await p2.goto(caseUrl + '/edit');
    await p2.getByLabel(/^Title/).fill('Changed elsewhere');
    await p2.getByRole('button', { name: 'Save changes' }).click();
    await p2.getByRole('heading', { name: 'Changed elsewhere' }).waitFor();
    await p2.close();
    await page.getByLabel(/^Title/).fill('My stale edit');
    await page.getByRole('button', { name: 'Save changes' }).click();
    await page.waitForSelector('[role=alert] >> text=/changed|modified|edited|version/i');
    console.log('[' + (await page.textContent('[role=alert]')).trim() + '] ');
    // The save error takes focus so it is visible at the top of the form.
    assert.strictEqual(await page.evaluate(() => document.activeElement?.getAttribute('role')), 'alert');
    await page.screenshot({ path: `${out}/05-conflict.png` });
    await page.getByRole('button', { name: 'Reload case' }).click();
    await page.waitForFunction(() => document.querySelector('main input.input')?.value === 'Changed elsewhere');
  });
  await step('cases page lists the most recent cases before a search', async () => {
    await page.locator('nav').getByRole('link', { name: 'All cases', exact: true }).click();
    const recent = page.getByRole('table', { name: 'Most recent cases' });
    await recent.waitFor();
    assert.strictEqual(await recent.locator('tbody tr').count(), 2);
    await page.screenshot({ path: `${out}/12-recent-cases.png` });
  });
  let projectUrl;
  await step('add an existing case from the project page', async () => {
    await page.click('nav >> text=+ Create case');
    await page.getByLabel(/^Title/).fill('DPYD before fluoropyrimidine');
    await page.getByRole('button', { name: 'Create case' }).click();
    await page.getByRole('heading', { name: 'DPYD before fluoropyrimidine' }).waitFor();
    await page.click('nav >> text=Projects');
    await page.getByRole('link', { name: 'Cardiology' }).click();
    await page.getByRole('region', { name: 'Triage' }).waitFor();
    projectUrl = page.url();
    await page.getByRole('button', { name: 'Add existing cases' }).click();
    await page.getByLabel(/Find a case to add/).fill('dpyd');
    await page.getByRole('button', { name: 'Add DPYD before fluoropyrimidine to Cardiology' }).click();
    await page.waitForSelector('text=Added "DPYD before fluoropyrimidine" to Cardiology.');
    await page.getByRole('region', { name: 'No step yet' }).getByRole('link', { name: 'DPYD before fluoropyrimidine' }).waitFor();
    // A case filed nowhere yet: the second case was created without a project.
    await page.getByLabel(/Find a case to add/).fill('clopidogrel');
    await page.getByRole('button', { name: 'Add Clopidogrel response check to Cardiology' }).click();
    await page.getByRole('region', { name: 'No step yet' }).getByRole('link', { name: 'Clopidogrel response check' }).waitFor();
    await page.screenshot({ path: `${out}/13-add-cases.png`, fullPage: true });
    await page.getByRole('button', { name: 'Done adding' }).click();
  });
  await step('drag cases between swim lanes', async () => {
    const lane = (name) => page.getByRole('region', { name });
    const card = (title) => page.locator('.board-card', { has: page.getByRole('link', { name: title, exact: true }) });
    await card('Changed elsewhere').waitFor();
    assert.strictEqual(await lane('Clinical review').locator('.board-card').count(), 1);
    await card('DPYD before fluoropyrimidine').dragTo(lane('Triage'));
    await page.waitForSelector('text=Moved "DPYD before fluoropyrimidine" to Triage.');
    await lane('Triage').getByRole('link', { name: 'DPYD before fluoropyrimidine' }).waitFor();
    await card('Changed elsewhere').dragTo(lane('Approved'));
    await page.waitForSelector('text=Moved "Changed elsewhere" to Approved.');
    await lane('Approved').getByRole('link', { name: 'Changed elsewhere' }).waitFor();
    // The keyboard-friendly alternative to dragging.
    await page.getByRole('combobox', { name: 'Move Clopidogrel response check to' }).selectOption({ label: 'Triage' });
    await lane('Triage').getByRole('link', { name: 'Clopidogrel response check' }).waitFor();
    await page.waitForSelector('text=Moved "Clopidogrel response check" to Triage.');
    // Review order: a case can't skip a step, even for an Admin; the card goes back.
    await card('DPYD before fluoropyrimidine').dragTo(lane('Approved'));
    await page.waitForSelector('text=/must pass through "Clinical review" before "Approved"/');
    await lane('Triage').getByRole('link', { name: 'DPYD before fluoropyrimidine' }).waitFor();
    await page.screenshot({ path: `${out}/14-board.png`, fullPage: true });
    // The move is in the case's history.
    await page.goto(caseUrl);
    await page.waitForSelector('.history >> text=Approved');
    await page.waitForSelector('text=/Complete: approved at "Approved"/');
    await page.goto(projectUrl);
    await lane('Approved').getByRole('link', { name: 'Changed elsewhere' }).waitFor();
  });
  await step('case page shows the review status and moves the case on', async () => {
    await page.goto(projectUrl);
    await page.getByRole('region', { name: 'Triage' }).getByRole('link', { name: 'Clopidogrel response check' }).click();
    await page.waitForSelector('text=/At "Triage". Next: "Clinical review"./');
    await page.getByRole('button', { name: 'Move to Clinical review' }).click();
    await page.getByRole('button', { name: 'Approve (move to Approved)' }).waitFor();
    await page.screenshot({ path: `${out}/16-review-status.png`, fullPage: true });
    await page.getByRole('button', { name: 'Approve (move to Approved)' }).click();
    await page.waitForSelector('text=/Complete: approved at "Approved"/');
    await page.goto(projectUrl);
  });
  await step('remove custom fields', async () => {
    await page.click('text=Custom fields');
    await page.locator('.new-field').getByLabel(/^Label/).fill('Temporary note');
    await page.getByRole('button', { name: 'Add field' }).click();
    const row = (key) => page.locator('.field-row', { has: page.locator('.mono', { hasText: new RegExp(`^${key}$`) }) });
    await row('temporary_note').waitFor();
    await row('temporary_note').getByRole('button', { name: 'Remove', exact: true }).click();
    await row('temporary_note').getByRole('button', { name: 'Remove field' }).click();
    await page.waitForSelector('text=Removed "Temporary note".');
    assert.strictEqual(await row('temporary_note').count(), 0);
    // A field cases hold values for: the Admin is told how many first.
    await row('dose_mg').getByRole('button', { name: 'Remove', exact: true }).click();
    await row('dose_mg').getByText('1 case has a value for "Dose (mg)".').waitFor();
    await page.screenshot({ path: `${out}/15-remove-field.png`, fullPage: true });
    await row('dose_mg').getByRole('button', { name: 'Delete field and 1 value' }).click();
    await page.getByText('Removed "Dose (mg)" and its values on 1 case.').waitFor();
    await page.goto(caseUrl);
    await page.getByRole('heading', { name: 'Changed elsewhere' }).waitFor();
    assert.strictEqual(await page.locator('dt', { hasText: 'Dose (mg)' }).count(), 0);
  });
  await step('second user signs up as Reader; admin promotes', async () => {
    const c2 = await browser.newContext({ ...ctxOpts, viewport: { width: 1360, height: 860 } }); const p2 = await c2.newPage();
    await p2.goto(base + '/signup');
    await p2.fill('input[name=name]', 'Riley Reader');
    await p2.fill('input[name=email]', 'riley@athena.test');
    await p2.fill('input[name=new-password]', 'Pharmacy-Notes-4471');
    await p2.fill('input[name=confirm-password]', 'Pharmacy-Notes-4471');
    await p2.click('button[type=submit]');
    await p2.waitForSelector('text=Welcome back, Riley');
    assert.strictEqual(await p2.locator('nav >> text=+ Create case').count(), 0);
    await p2.goto(caseUrl);
    await p2.getByRole('heading', { name: 'Changed elsewhere' }).waitFor();
    assert.strictEqual(await p2.getByRole('link', { name: 'Update case' }).count(), 0);
    await page.click('[aria-label^="Account menu"]');
    await page.screenshot({ path: `${out}/06-menu.png` });
    await page.click('role=menuitem[name=Permissions]');
    const row = page.locator('.permissions li', { hasText: 'Riley Reader' });
    await row.getByRole('radio', { name: 'Creator' }).click();
    await page.waitForSelector('text=Riley Reader is now Creator.');
    await page.screenshot({ path: `${out}/07-permissions.png` });
    await p2.goto(base + '/');
    await p2.waitForSelector('nav >> text=+ Create case');
    // Last admin protection
    const me = page.locator('.permissions li', { hasText: 'Avery Admin' });
    await me.getByRole('radio', { name: 'Reader' }).click();
    await page.waitForSelector('[role=alert]');
    console.log('[' + (await page.textContent('[role=alert]')).trim() + '] ');
    await c2.close();
  });
  await step('profile + edit', async () => {
    await page.click('[aria-label^="Account menu"]');
    await page.click('role=menuitem[name=Profile]');
    await page.getByRole('link', { name: 'Edit profile' }).click();
    await page.locator('input[type=file]').setInputFiles(require('path').join(__dirname, 'avatar.png'));
    await page.waitForSelector('main img.avatar');
    await page.waitForSelector('header img.avatar');
    await page.getByLabel('Bio').fill('Clinical operations lead.');
    await page.getByRole('button', { name: 'Save changes' }).click();
    await page.waitForURL(/\/users\/U[0-9A-Z]{10}$/);
    await page.waitForSelector('main p >> text=Clinical operations lead.');
    await page.screenshot({ path: `${out}/11-profile.png` });
  });
  await step('delete case', async () => {
    await page.goto(caseUrl);
    await page.getByRole('button', { name: 'Delete' }).click();
    await page.getByRole('button', { name: 'Delete case' }).click();
    await page.waitForSelector('text=Welcome back');
    await page.goto(caseUrl);
    await page.getByRole('heading', { name: 'Not found' }).waitFor();
  });
  await step('logout', async () => {
    await page.click('[aria-label^="Account menu"]');
    await page.click('role=menuitem[name="Sign out"]');
    await page.waitForURL(/login/);
    await page.goto(base + '/');
    await page.waitForURL(/login/);
  });
  console.log('console errors:', JSON.stringify(errors));
  console.log('4xx/5xx api responses:', JSON.stringify(bad));
  await browser.close();
  assert.deepStrictEqual(fatal, [], 'uncaught page errors or API 5xx responses');
  console.log('PASSED');
})().catch(e => { console.error('FAILED', e.message.split('\n').slice(0, 6).join('\n')); process.exit(1); });
