/** Connected and expanded header controls stay usable as their intrinsic content wraps.
 * Real static/API serving; only synthetic editor files and local UI state. No run/launch.
 */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdir, writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {dirname, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {waitForMetadata} from './fixture_metadata.mjs';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
for (const name of ['EDITOR_PYTHON', 'CONSOLE_PLAYWRIGHT_MODULE', 'CONSOLE_BROWSER_EXECUTABLE']) assert.ok(process.env[name], `Set ${name}`);
const server = spawn(process.env.EDITOR_PYTHON, ['-m', 'tests.browser.workflow_editor_server'], {cwd: root, stdio: ['ignore', 'pipe', 'pipe']});
let browser, errors = '';
server.stderr.on('data', chunk => { errors += chunk; });
const rows = [], core = ['theme-preference', 'onboarding-help', 'settings-toggle'];
try {
  const metadata = await waitForMetadata(server, {timeoutMs: 15000});
  const {chromium} = createRequire(import.meta.url)(process.env.CONSOLE_PLAYWRIGHT_MODULE);
  browser = await chromium.launch({headless: true, executablePath: process.env.CONSOLE_BROWSER_EXECUTABLE});
  const page = await browser.newPage(), faults = [];
  page.on('pageerror', error => faults.push(error.message));
  async function check(state, labels) {
    for (const width of [320, 390, 720, 1440]) {
      await page.setViewportSize({width, height: 1000});
      for (const mode of ['light', 'dark']) {
        await page.locator('#theme-preference').selectOption(mode);
        const geometry = await page.evaluate(() => {
          const box = element => {
            const rect = element.getBoundingClientRect();
            return {id: element.id, left: rect.left, right: rect.right, top: rect.top, height: rect.height, width: rect.width};
          };
          return {width: innerWidth, scrollWidth: document.documentElement.scrollWidth,
            controls: [...document.querySelectorAll('header.console-header button, header.console-header select, header.console-header input')]
              .filter(element => element.getClientRects().length && getComputedStyle(element).visibility !== 'hidden').map(box)};
        });
        const label = `${state}/${labels}/${width}/${mode}`;
        assert.ok(geometry.scrollWidth <= width, `${label}: page overflow`);
        const required = state === 'expanded' ? [...core, 'token'] : [...core, 'access-change', 'access-disconnect'];
        for (const id of required) assert.ok(geometry.controls.some(control => control.id === id), `${label}: ${id} remains visible`);
        if (state === 'expanded') assert.ok(await page.locator('#access-form button').isVisible(), `${label}: Connect remains visible`);
        for (const [index, control] of geometry.controls.entries()) {
          assert.ok(control.width > 0 && control.height > 0 && control.left >= 0 && control.right <= width, `${label}: ${JSON.stringify(control)}`);
          await page.locator('header.console-header').locator('button:visible, select:visible, input:visible').nth(index).click({trial: true});
        }
        if (state === 'connected' && labels === 'ordinary' && width === 1440) {
          const centers = geometry.controls.filter(control => core.includes(control.id)).map(control => control.top + control.height / 2);
          assert.ok(Math.max(...centers) - Math.min(...centers) < 2, 'Ordinary desktop controls keep one compact row');
        }
        await page.locator('#theme-preference').focus();
        assert.equal(await page.evaluate(() => document.activeElement.id), 'theme-preference');
        assert.equal(await page.locator('label[for="theme-preference"]').textContent(), 'Color theme');
        await page.locator('#settings-toggle').click();
        assert.equal(await page.locator('#settings-toggle').getAttribute('aria-expanded'), 'true');
        assert.ok(await page.locator('#settings-panel').isVisible());
        await page.locator('#settings-toggle').click();
        assert.equal(await page.locator('#settings-toggle').getAttribute('aria-expanded'), 'false');
        rows.push({state, labels, mode, ...geometry});
      }
    }
  }
  for (const labels of ['ordinary', 'long']) {
    await page.goto(metadata.origin);
    if (labels === 'long') await page.evaluate(() => {
      document.querySelector('.brand span').textContent = 'Local research console with several configured workflows';
      document.querySelector('#onboarding-help').append(' and guidance');
      document.querySelector('#settings-toggle').append(' and preferences');
    });
    await check('expanded', labels);
    await page.setViewportSize({width: 1440, height: 1000});
    await page.locator('#token').fill(metadata.token);
    await page.locator('#access-form button').click();
    await page.locator('#access-status').filter({hasText: 'Connected.'}).waitFor();
    await check('connected', labels);
  }
  assert.deepEqual(faults, []);
  if (process.env.CONSOLE_EVIDENCE_DIR) {
    await mkdir(process.env.CONSOLE_EVIDENCE_DIR, {recursive: true});
    await writeFile(resolve(process.env.CONSOLE_EVIDENCE_DIR, 'header-geometry.json'), JSON.stringify(rows, null, 2));
  }
  console.log(`PASS responsive header: ${rows.length} width/theme/connection/content cases; all controls visible/actionable, keyboard theme focus, Settings disclosure and compact desktop row.`);
} finally {
  if (browser) await browser.close();
  server.kill('SIGTERM');
  if (errors && process.exitCode) process.stderr.write(errors);
}
