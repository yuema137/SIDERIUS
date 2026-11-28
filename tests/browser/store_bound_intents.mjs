/** Real Chromium + HTTP, synthetic operation admission only. No scientific execution.
 * CONSOLE_PLAYWRIGHT_MODULE and CONSOLE_BROWSER_EXECUTABLE select installed tools.
 * Optional CONSOLE_EVIDENCE_DIR saves the two-store HTTP log and assertion summary.
 * The isolated page loads shipped session/intent/native/legacy controllers and DOM;
 * unrelated panels are omitted to keep their explicit Monitor reads out of the census.
 */
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile, mkdir, writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {dirname, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const assets = resolve(root, 'src/tools/candidate_console/static');
for (const key of ['CONSOLE_PLAYWRIGHT_MODULE', 'CONSOLE_BROWSER_EXECUTABLE']) assert.ok(process.env[key], `Set ${key}`);
const A = 'a'.repeat(32), B = 'b'.repeat(32), digest = 'd'.repeat(64);
const calls = [], operations = new Map(), held = new Map();
let activeStore = null, holdReview = false, releaseReview = null, delayChoices = false;
const choiceResponses = [];
const readiness = {ready: true, required_names: [], omitted_names: [], unresolved_routes: [], present_names: [], missing_names: [], file_status: 'not_needed', instructions: []};
const task = {task_id: 'same-task', label: 'Same task on both stores', task_manifest: '/fixture/task', data_root: '/fixture/data', llm_config_file: '/fixture/llm', preparation_root: '/fixture/prepared', candidate_root: '/fixture/candidates', preparation_timeout_seconds: 120, candidate_timeout_seconds: 300};
const server = createServer(async (req, res) => {
  const path = new URL(req.url, 'http://localhost').pathname;
  const reply = (json, status = 200) => {res.writeHead(status, {'Content-Type': 'application/json'}); res.end(JSON.stringify(json));};
  if (!path.startsWith('/api/')) {
    try {
      let content = await readFile(resolve(assets, path === '/' ? 'index.html' : path.slice(1)));
      if (path === '/') content = content.toString().replace(/<script\b[^>]*src="([^"]+)"[^>]*><\/script>/g, (tag, src) => ['/session.js', '/intent-store.js', '/app.js', '/native-chain.js'].includes(src) ? tag : '').replace(/<link[^>]+rel="stylesheet"[^>]*>/g, '').replace(/\s+hidden\b/g, '');
      res.writeHead(200, {'Content-Type': path === '/' ? 'text/html' : path.endsWith('.js') ? 'text/javascript' : 'text/css'}); res.end(content);
    } catch {res.writeHead(404); res.end();}
    return;
  }
  const token = req.headers.authorization?.slice(7);
  const store = activeStore || (token === 'A' ? A : B);
  let raw = ''; for await (const chunk of req) raw += chunk;
  const payload = raw ? JSON.parse(raw) : undefined;
  calls.push({store, method: req.method, path, payload});
  if (path === '/api/choices') return reply({operations_store_id: store, tasks: [task]});
  if (path === '/api/native-chain/choices') {
    if (delayChoices) await new Promise(resolve => choiceResponses.push(resolve));
    return reply([{choice_id: 'same-choice', label: 'Native choice on ' + store}]);
  }
  if (path === '/api/native-chain/review') return reply({choice_id: 'same-choice', request_digest: digest, credential_readiness: readiness, admission: {run_name: 'offline', recipe: 'fixture', input_files: []}, capture_path: '/fixture/capture', read_only: [], devices: [], environment_names: []});
  if (['/api/native-chain/launch', '/api/preparations', '/api/candidates'].includes(path)) {
    const id = payload.operation_id || payload.candidate_operation_id;
    const key = store + '/' + id;
    const previous = operations.get(key);
    if (!previous) operations.set(key, {id, kind: path.includes('native-chain') ? 'native_chain' : path === '/api/preparations' ? 'prepare' : 'candidate', payload, dispatches: 1});
    // First response stays pending until the browser has switched stores. Repeated
    // UUIDs return existing admission without another synthetic dispatch.
    if (!previous) {held.set(id, () => reply({observation: 'started'}, 202)); return;}
    return reply({observation: 'existing'}, 202);
  }
  if (/^\/api\/preparations\/[^/]+\/review$/.test(path)) {
    const id = path.split('/')[3];
    if (holdReview) await new Promise(resolve => {releaseReview = resolve;});
    return reply({prepare_operation_id: id, prepared_digest: digest, task_id: task.task_id, task_label: task.label, run_name: 'offline', stages: [], routes: [], credential_readiness: readiness, devices: [], environment_names: [], read_only: []});
  }
  if (path.endsWith('/tokens')) return reply({availability: 'not_applicable', reason: 'preparation_not_applicable', groups: [], quality: {partial: false}, observed_at: 'now'});
  if (path.endsWith('/log')) return reply({next_offset: 0, observed_size: 0, text: '', missing: true});
  if (path.endsWith('/graph-results')) return reply({error: {code: 'not_found', message: 'No graph'}}, 404);
  if (path.startsWith('/api/operations/')) {
    const id = path.split('/')[3], op = operations.get(store + '/' + id);
    if (!op) return reply({error: {code: 'unknown_operation', message: 'Unknown operation'}}, 404);
    return reply({operation_id: id, kind: op.kind, request_digest: digest, state: 'completed', receipt_available: op.kind === 'prepare', process: {status: 'exited'}, observed_at: 'now'});
  }
  return reply({error: {message: 'Unimplemented fixture route ' + path}}, 404);
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const origin = `http://127.0.0.1:${server.address().port}`;
const {chromium} = createRequire(import.meta.url)(process.env.CONSOLE_PLAYWRIGHT_MODULE);
let browser;
const faults = [];
async function until(predicate) {
  const end = Date.now() + 15000;
  while (!await predicate()) {assert.ok(Date.now() < end, 'Browser assertion timed out'); await new Promise(r => setTimeout(r, 25));}
}
async function connect(page, token) {
  await page.locator('#access-change').evaluate(el => el.click());
  await page.locator('#token').fill(token); await page.locator('#access-form').evaluate(el => el.requestSubmit());
  await until(() => page.evaluate(() => window.consoleSession.connected));
}
async function pageFor(unknownStore = false) {
  const page = await browser.newPage(); page.on('pageerror', e => faults.push(e.message));
  await page.addInitScript(() => {
    window.consoleNavigation = {view: 'home', operation: '', isOperationId: id => /^[0-9a-f-]{36}$/.test(id)};
    window.operationStop = {mount: () => ({render() {}, observation() {}})};
    window.operationOutcome = {sentence: () => 'Completed', failed: () => false, terminal: () => true, cause: () => null};
    for (const name of ['renderNativeChain', 'renderGraphResults', 'renderLoopControl']) window[name] = () => {};
    window.loopEndedSentence = () => '';
    window.presentTokenSnapshot = () => {};
  });
  await page.goto(origin);
  if (unknownStore) await page.evaluate(() => {window.consoleNavigation.operation = '11111111-1111-4111-8111-111111111111';});
  await connect(page, 'A');
  await page.locator('details').evaluateAll(els => els.forEach(el => {el.open = true;}));
  return page;
}
async function blocked(page, ids, status, buttons) {
  await connect(page, 'B');
  await until(async () => (await page.locator(status).textContent()).includes(B));
  for (const id of ids) assert.ok((await page.content()).includes(id), 'Retain original UUID evidence');
  for (const button of buttons) {
    assert.equal(await page.locator(button).isEnabled(), false, button + ' disabled on wrong store');
    await page.locator(button).evaluate(el => el.dispatchEvent(new Event('click', {bubbles: true})));
  }
  // This crosses multiple production poll ticks: accepted legacy preparation
  // reads must stay fenced, even though both stores expose identical task ids.
  await page.waitForTimeout(2200);
  assert.deepEqual(calls.filter(c => c.store === B && (c.method === 'POST' || ids.some(id => c.path.includes(id)))), [], 'No old UUID checks or frozen payload replay against B');
}
try {
  browser = await chromium.launch({headless: true, executablePath: process.env.CONSOLE_BROWSER_EXECUTABLE});
  // Discovering a store after a deep-link connection must populate choices without
  // requiring another Home navigation; old choices responses must not own new latches.
  const race = await pageFor(true);
  assert.equal(await race.evaluate(() => window.consoleSession.operationsStoreId), null);
  await race.evaluate(() => {window.consoleNavigation.operation = '';});
  await race.evaluate(() => window.consoleSession.choices());
  await until(async () => await race.locator('#native-chain-choice option').count() === 2);
  delayChoices = true;
  const home = () => race.evaluate(() => window.dispatchEvent(new CustomEvent('console-view', {detail: {view: 'home', valid: true}})));
  await home(); await until(() => choiceResponses.length === 1);
  await race.locator('#native-chain-choice').selectOption('same-choice');
  let received = race.waitForResponse('**/api/native-chain/choices');
  choiceResponses.shift()(); await (await received).finished();
  await home(); await until(() => choiceResponses.length === 1);
  activeStore = B; await race.evaluate(() => window.consoleSession.choices());
  await until(() => choiceResponses.length === 2);
  received = race.waitForResponse('**/api/native-chain/choices');
  choiceResponses.shift()(); await (await received).finished();
  const countBefore = calls.filter(c => c.path === '/api/native-chain/choices').length;
  await home();
  assert.equal(calls.filter(c => c.path === '/api/native-chain/choices').length, countBefore, 'Old finally cannot release newer choices latch');
  received = race.waitForResponse('**/api/native-chain/choices');
  choiceResponses.shift()(); await (await received).finished();
  await until(async () => (await race.locator('#native-chain-choice').textContent()).includes(B));
  await race.close(); activeStore = null; delayChoices = false;

  const native = await pageFor();
  await native.locator('#native-chain-choice').selectOption('same-choice');
  await native.locator('#native-chain-review').click();
  await until(() => native.locator('#native-chain-launch').isEnabled());
  await native.locator('#native-chain-launch').click();
  await until(() => held.size === 1);
  const nativeId = [...held.keys()][0];
  await blocked(native, [nativeId], '#native-chain-status', ['#native-chain-check', '#native-chain-retry', '#native-chain-new']);
  held.get(nativeId)(); held.delete(nativeId);
  await native.evaluate(() => {window.consoleNavigation.operation = '11111111-1111-4111-8111-111111111111';});
  await connect(native, 'A');
  assert.equal(await native.evaluate(() => window.consoleSession.operationsStoreId), null, 'Explicit Monitor reconnect has no verified store identity');
  assert.match(await native.locator('#native-chain-status').textContent(), /unknown/);
  for (const button of ['#native-chain-check', '#native-chain-retry']) {
    assert.equal(await native.locator(button).isEnabled(), false);
    await native.locator(button).evaluate(el => el.dispatchEvent(new Event('click')));
  }
  assert.equal(calls.filter(c => c.path === '/api/native-chain/launch').length, 1);
  await native.evaluate(() => {window.consoleNavigation.operation = '';});
  await connect(native, 'A');
  await until(async () => (await native.locator('#native-chain-status').textContent()).includes('Admission observed'));
  assert.equal(calls.filter(c => c.path === '/api/native-chain/launch').length, 1, 'Same-store recovery observes without repost');
  // Change identity without changing session revision: choices emits console-store.
  const revision = await native.evaluate(() => window.consoleSession.revision);
  activeStore = B; await native.evaluate(() => window.consoleSession.choices());
  assert.equal(await native.evaluate(() => window.consoleSession.revision), revision);
  assert.equal(await native.locator('#native-chain-check').isEnabled(), false);
  activeStore = A; await native.evaluate(() => window.consoleSession.choices());
  await until(() => native.locator('#native-chain-new').isEnabled());
  await native.close();
  activeStore = null;

  const legacy = await pageFor();
  await legacy.locator('#run-name').fill('store-bound');
  await legacy.locator('#prepare-form').evaluate(el => el.requestSubmit());
  await until(() => held.size === 1);
  const prepId = [...held.keys()][0];
  await blocked(legacy, [prepId], '#prepare-status', ['#prepare-button', '#new-preparation']);
  await legacy.locator('#prepare-form').evaluate(el => el.dispatchEvent(new Event('submit', {bubbles: true, cancelable: true})));
  held.get(prepId)(); held.delete(prepId);
  await connect(legacy, 'A');
  await until(() => legacy.locator('#prepare-button').isEnabled());
  await legacy.locator('#prepare-form').evaluate(el => el.requestSubmit());
  await until(() => legacy.locator('#launch-button').isEnabled());
  const prepPosts = calls.filter(c => c.path === '/api/preparations');
  assert.equal(prepPosts.length, 2); assert.deepEqual(prepPosts[0].payload, prepPosts[1].payload);
  assert.equal(operations.get(A + '/' + prepId).dispatches, 1);

  // Late review from A cannot authorize B, even with unchanged session revision.
  holdReview = true;
  await legacy.locator('#refresh-review').click();
  await until(() => releaseReview !== null);
  const legacyRevision = await legacy.evaluate(() => window.consoleSession.revision);
  activeStore = B; await legacy.evaluate(() => window.consoleSession.choices());
  assert.equal(await legacy.evaluate(() => window.consoleSession.revision), legacyRevision);
  holdReview = false; releaseReview(); releaseReview = null;
  await legacy.waitForTimeout(100);
  assert.equal(await legacy.locator('#launch-button').isEnabled(), false, 'Late A review cannot authorize B');
  activeStore = null; await connect(legacy, 'A');
  await until(() => legacy.locator('#launch-button').isEnabled());

  // A retained readiness review alone cannot authorize a first launch on B.
  await blocked(legacy, [prepId], '#prepare-status', ['#launch-button', '#refresh-review', '#new-preparation']);
  await connect(legacy, 'A');
  await legacy.locator('#launch-button').click();
  await until(() => held.size === 1);
  const candidateId = [...held.keys()][0];
  await blocked(legacy, [prepId, candidateId], '#launch-status', ['#launch-button', '#refresh-review', '#new-preparation']);
  held.get(candidateId)(); held.delete(candidateId);
  await connect(legacy, 'A');
  await until(() => legacy.locator('#launch-button').isEnabled());
  await legacy.locator('#launch-button').click();
  await until(async () => (await legacy.locator('#launch-status').textContent()).includes('existing'));
  const candidatePosts = calls.filter(c => c.path === '/api/candidates');
  assert.equal(candidatePosts.length, 2); assert.deepEqual(candidatePosts[0].payload, candidatePosts[1].payload);
  assert.equal(operations.get(A + '/' + candidateId).dispatches, 1);
  assert.deepEqual(faults, []);
  if (process.env.CONSOLE_EVIDENCE_DIR) {
    await mkdir(process.env.CONSOLE_EVIDENCE_DIR, {recursive: true});
    await writeFile(resolve(process.env.CONSOLE_EVIDENCE_DIR, 'store-bound-intents.json'), JSON.stringify({root, stores: [A, B], calls, operations: [...operations.values()], faults}, null, 2));
  }
  console.log('PASS store-bound native, preparation, review and candidate intents; same-store dispatches=1 each; cross-store old-UUID reads/posts=0');
} finally {
  for (const release of held.values()) release();
  for (const release of choiceResponses) release();
  if (browser) await browser.close();
  await new Promise(r => server.close(r));
}
