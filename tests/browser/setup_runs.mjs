/** #1193/#1159: deferred reads exercise the shipped Run-list controller and event paths. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import test from 'node:test';

const source = readFileSync(new URL('../../src/tools/candidate_console/static/setup-runs.js', import.meta.url), 'utf8');
const first = {operation_id: '44444444-4444-4444-8444-444444444444', run_name: 'first',
  kind: 'candidate', admitted_at: '2026-10-29T10:00:00+00:00', state: 'completed'};
const second = {...first, operation_id: '55555555-5555-4555-8555-555555555555', run_name: 'second'};
const settle = () => new Promise(resolve => setImmediate(resolve));
function harness() {
  const elements = new Map(), listeners = new Map(), subscribers = [], requests = [];
  const node = () => ({children: [], textContent: '', hidden: false, disabled: false, listeners: {},
    append(...items) { this.children.push(...items); }, replaceChildren() { this.children = []; },
    addEventListener(name, callback) { this.listeners[name] = callback; }});
  const element = id => { if (!elements.has(id)) elements.set(id, node()); return elements.get(id); };
  const session = {connected: true, revision: 1, operationsStoreId: 'a'.repeat(32),
    subscribe(callback) { subscribers.push(callback); }, request(path) {
      let resolve, reject;
      const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
      requests.push({path, resolve, reject}); return promise;
    }};
  const window = {consoleSession: session, experimentSetups: {current: {id: 'setup-a', taskId: 'task-a'}},
    consoleNavigation: {view: 'run', isOperationId: id => /^[0-9a-f-]{36}$/.test(id)},
    addEventListener(name, callback) { if (!listeners.has(name)) listeners.set(name, []); listeners.get(name).push(callback); }};
  runInNewContext(source, {window, document: {getElementById: element, createElement: node}});
  const emit = (name, detail = {}) => { for (const callback of listeners.get(name) || []) callback({detail}); };
  const refresh = () => element('setup-runs-refresh').listeners.click();
  const links = () => element('setup-runs-list').children.map(row => row.children[0].href);
  const status = () => element('setup-runs-status').textContent;
  const respond = async (value, index = requests.length - 1) => { requests[index].resolve(value); await settle(); };
  const fail = async (error, index = requests.length - 1) => { requests[index].reject(error); await settle(); };
  const publish = () => { for (const callback of subscribers) callback({connected: session.connected, revision: session.revision}); };
  return {window, session, element, requests, emit, refresh, links, status, respond, fail, publish};
}
async function populated() {
  const h = harness(); h.emit('console-view', {view: 'run'});
  await h.respond({operations: [first, second], incomplete: true, unreadable: 2});
  assert.deepEqual(h.links(), ['#monitor/' + first.operation_id, '#monitor/' + second.operation_id]);
  assert.match(h.status(), /2 runs.*older runs may be missing.*2 records could not be verified/);
  return h;
}

test('manual and observed refresh retain links pending, then replace authoritative rows', async () => {
  const h = await populated();
  for (const start of [h.refresh, () => h.emit('setup-run-observed', {project: 'setup-a'})]) {
    const before = h.links(); start();
    assert.deepEqual(h.links(), before, 'same-binding rows remain during the deferred read');
    assert.match(h.status(), /Reading/); assert.equal(h.element('setup-runs-refresh').disabled, true);
    assert.equal(h.requests.at(-1).path, 'operations?limit=50&project_id=setup-a');
    await h.respond({operations: [second]});
    assert.deepEqual(h.links(), ['#monitor/' + second.operation_id]);
    assert.equal(h.element('setup-runs-refresh').disabled, false);
  }
  h.emit('setup-run-observed', {project: 'other'});
  assert.equal(h.requests.length, 3, 'unrelated runs do not refresh');
});

for (const result of ['empty', 'malformed', 'error']) {
  test(`${result} response clears previous rows rather than exposing a stale cache`, async () => {
    const h = await populated(); h.refresh(); assert.equal(h.links().length, 2);
    if (result === 'error') await h.fail(new Error('unavailable'));
    else await h.respond(result === 'empty' ? {operations: []} : {});
    assert.deepEqual(h.links(), []);
    assert.match(h.status(), result === 'empty' ? /No runs of this setup yet/ : /could not be read.*Use Refresh/);
    if (result !== 'empty') {
      h.emit('experiment-setup'); assert.equal(h.requests.length, 3, 'failure is not cached as success');
    }
  });
}

const changes = {
  project: h => { h.window.experimentSetups.current = {id: 'setup-b', taskId: 'task-a'}; h.emit('experiment-setup'); },
  task: h => { h.window.experimentSetups.current.taskId = 'task-b'; h.emit('experiment-setup'); },
  unbound: h => { h.window.experimentSetups.current.taskId = null; h.emit('experiment-setup'); },
  store: h => { h.session.operationsStoreId = 'b'.repeat(32); h.emit('console-store'); },
  revision: h => { h.session.revision++; h.publish(); },
  disconnect: h => { h.session.connected = false; h.session.revision++; h.publish(); },
  closed: h => { h.window.experimentSetups.current = null; h.emit('experiment-setup'); }
};
for (const [name, change] of Object.entries(changes)) {
  for (const offRun of [false, true]) {
    test(`${name} invalidates rows and pending responses ${offRun ? 'off' : 'on'} Run`, async () => {
      const h = await populated(); h.refresh(); const old = h.requests.length - 1;
      if (offRun) { h.window.consoleNavigation.view = 'workflow'; h.emit('console-view', {view: 'workflow'}); }
      change(h);
      assert.deepEqual(h.links(), [], 'incompatible rows clear before the next read completes');
      const count = h.requests.length, status = h.status(), disabled = h.element('setup-runs-refresh').disabled;
      if (offRun || ['disconnect', 'closed'].includes(name)) assert.equal(count, 2, 'no background/disconnected read');
      else assert.equal(count, 3);
      await h.respond({operations: [first]}, old);
      assert.deepEqual(h.links(), []); assert.equal(h.status(), status);
      assert.equal(h.element('setup-runs-refresh').disabled, disabled, 'stale finally does not unlock a newer request');
      if (count === 3) { await h.respond({operations: [second]}); assert.deepEqual(h.links(), ['#monitor/' + second.operation_id]); }
      if (name === 'closed') assert.equal(h.element('setup-runs').hidden, true);
      if (['disconnect', 'closed'].includes(name)) assert.equal(disabled, true);
    });
  }
}

test('only newest same-binding read can render or report an error', async () => {
  const h = await populated(); h.refresh(); const old = h.requests.length - 1;
  h.emit('setup-run-observed', {project: 'setup-a'});
  await h.fail(new Error('older read failed'), old);
  assert.equal(h.links().length, 2); assert.match(h.status(), /Reading/);
  assert.equal(h.element('setup-runs-refresh').disabled, true);
  await h.respond({operations: [second]});
  h.refresh(); const earlier = h.requests.length - 1;
  h.refresh(); await h.respond({operations: []});
  await h.respond({operations: [first]}, earlier);
  assert.deepEqual(h.links(), []); assert.match(h.status(), /No runs of this setup yet/);
});
