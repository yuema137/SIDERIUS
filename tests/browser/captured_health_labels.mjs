/** Actual prepared native modes → captured facts → Chromium, with an owner-label mutation.
 * Local guarded fake provider is used only to prepare; no candidate/training is launched.
 */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtemp, mkdir, writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {createServer} from 'node:net';
import {tmpdir} from 'node:os';
import {dirname, resolve, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {waitForMetadata} from './fixture_metadata.mjs';
import {showAllConsoleSections} from './console_view_flags.mjs';
const checkout = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
for (const name of ['EDITOR_PYTHON', 'CONSOLE_PLAYWRIGHT_MODULE', 'CONSOLE_BROWSER_EXECUTABLE']) assert.ok(process.env[name], `Set ${name}`);
const evidence = process.env.CONSOLE_EVIDENCE_DIR || await mkdtemp(join(tmpdir(), 'siderius-health-labels-'));
await mkdir(evidence, {recursive: true});
const children = [], results = [], faults = [];
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(predicate, timeout = 30000) { const end = Date.now() + timeout; while (!await predicate()) {if (Date.now() > end) throw new Error('Condition timed out'); await delay(50);} }
function start(module, ...args) {
  const child = spawn(process.env.EDITOR_PYTHON, ['-m', module, ...args], {cwd: checkout, stdio: ['ignore', 'pipe', 'pipe']});
  child.output = ''; child.errors = ''; child.stdout.on('data', x => {child.output += x;}); child.stderr.on('data', x => {child.errors += x;}); children.push(child); return child;
}
async function completed(child) { await until(() => child.exitCode !== null, 180000); assert.equal(child.exitCode, 0, child.errors); return child.output; }
async function stop(child) { if (!child || child.exitCode !== null || child.signalCode !== null) return; child.kill('SIGTERM'); await until(() => child.exitCode !== null || child.signalCode !== null); }
async function origin() { const probe = createServer(); await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve)); const port = probe.address().port; await new Promise(resolve => probe.close(resolve)); return `http://127.0.0.1:${port}`; }
let browser;
try {
  const providerRoot = await mkdtemp(join(evidence, 'provider-'));
  const provider = start('tests.browser.reusable_candidate_fixture', 'provider', providerRoot);
  const {endpoint} = await waitForMetadata(provider);
  const {chromium} = createRequire(import.meta.url)(process.env.CONSOLE_PLAYWRIGHT_MODULE);
  browser = await chromium.launch({headless: true, executablePath: process.env.CONSOLE_BROWSER_EXECUTABLE}); showAllConsoleSections(browser);
  for (const mode of ['observe_only', 'blocking', 'absent']) {
    const root = await mkdtemp(join(evidence, mode + '-')), url = await origin();
    const metadata = JSON.parse((await completed(start('tests.browser.captured_health_fixture', 'setup', root, '--origin', url, '--endpoint', endpoint, '--health-mode', mode))).trim().split('\n').at(-1));
    const server = start('tests.browser.captured_health_fixture', 'serve', root);
    const context = await browser.newContext(), page = await context.newPage();
    page.on('pageerror', error => faults.push(error.message));
    await until(async () => {try {return (await fetch(url)).ok;} catch {return false;}});
    await page.goto(url + '/#workflow'); await page.locator('#token').fill(metadata.token); await page.locator('#access-form button').click();
    await page.locator('#access-status').filter({hasText: 'Connected.'}).waitFor(); await page.locator('#editor-status').filter({hasText: 'Opened '}).waitFor();
    await page.locator('nav a[href="#run"]').click(); await page.locator('#capture-earlier').evaluate(el => {el.open = true;});
    await page.locator('#capture-task').selectOption('synthetic');
    await page.locator(`#capture-run option[value="${metadata.captures[0].run_id}"]`).waitFor({state: 'attached'});
    await page.locator('#capture-run').selectOption(metadata.captures[0].run_id); await page.locator('#capture-open').click();
    await page.locator('#capture-status').filter({hasText: 'Prepared run opened'}).waitFor();
    const responsePromise = page.waitForResponse(response => response.url().endsWith('/reusable-captures/review') && response.request().method() === 'POST');
    await page.locator('#capture-review').click(); const response = await responsePromise; assert.ok(response.ok()); const view = await response.json();
    const expected = mode === 'absent' ? 'Not declared' : `Owner label: ${mode}`;
    await page.locator('#capture-summary').filter({hasText: 'Health mode: ' + expected}).waitFor();
    assert.equal(view.facts.training.healthgate_mode, mode === 'absent' ? null : mode);
    assert.equal(view.facts.training.healthgate_mode_label, mode === 'absent' ? undefined : expected);
    for (const fallback of [undefined, 'unknown-mode']) {
      await page.route('**/reusable-captures/review', async route => {const response = await route.fetch(), value = await response.json(); delete value.facts.training.healthgate_mode_label; value.facts.training.healthgate_mode = fallback; await route.fulfill({response, json: value});});
      await page.locator('#capture-review').click(); await page.locator('#capture-summary').filter({hasText: 'Health mode: Not declared'}).waitFor(); await page.unroute('**/reusable-captures/review');
    }
    results.push({mode, expected, nativeMode: view.facts.training.healthgate_mode, requestDigest: view.request_digest, sourceSha256: view.source_sha256});
    await context.close(); await stop(server);
  }
  assert.deepEqual(faults, []); await writeFile(join(evidence, 'result.json'), JSON.stringify({result: 'PASS', results, faults}, null, 2)); console.log(JSON.stringify({result: 'PASS', evidence, cases: results.length}));
} finally { if (browser) await browser.close(); for (const child of children) await stop(child); await writeFile(join(evidence, 'processes.json'), JSON.stringify(children.map(child => ({exitCode: child.exitCode, signalCode: child.signalCode, errors: child.errors})), null, 2)); }
