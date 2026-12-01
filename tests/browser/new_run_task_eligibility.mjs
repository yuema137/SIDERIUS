/** #1159 N6/N7: actual preparation controller, deferred choices/reviews and DOM events.
 * No browser/server/provider effects; session and retained-operation boundaries are faked. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {randomUUID} from 'node:crypto';
import test from 'node:test';

const source = readFileSync(new URL('../../src/tools/candidate_console/static/new-run.js', import.meta.url), 'utf8');
const a = {task_id: 'task-a', label: 'Task A', reusable_runs_root: null};
const b = {task_id: 'task-b', label: 'Task B', reusable_runs_root: '/runs/b'};
const enabledA = {...a, reusable_runs_root: '/runs/a'};
const settle = () => new Promise(resolve => setImmediate(resolve));
function harness({locked = null, stored = null} = {}) {
  const elements = new Map(), listeners = new Map(), subscribers = [], requests = [], observations = [];
  function node(tag = '') {
    let value = '';
    return {tag, children: [], textContent: '', hidden: false, disabled: false, listeners: {},
      classList: {toggle() {}}, toggleAttribute() {}, focus() {}, scrollIntoView() {},
      get options() { return this.children; },
      get value() { return value; },
      set value(next) { value = tag === 'select' && !this.children.some(v => v.value === next) ? '' : next; },
      append(...items) { this.children.push(...items); },
      replaceChildren(...items) { this.children = items; if (tag === 'select') value = items[0]?.value || ''; },
      addEventListener(name, callback) { this.listeners[name] = callback; }};
  }
  const element = id => { if (!elements.has(id)) elements.set(id, node(['new-run-task', 'new-run-version'].includes(id) ? 'select' : '')); return elements.get(id); };
  const option = (value, textContent) => Object.assign(node('option'), {value, textContent});
  element('new-run-task').replaceChildren(option('', 'Choose task and resources'));
  element('new-run-version').replaceChildren(option('', 'Latest saved'));
  function request(path, body) {
    let resolve, reject;
    const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
    requests.push({path, body, resolve, reject}); return promise;
  }
  const session = {connected: true, revision: 1,
    subscribe(callback) { subscribers.push(callback); }, request, choices: () => request('choices')};
  const coordinator = {read: () => stored && {value: stored}, subscribe() {}, eligible: () => true,
    same: (_, exact) => exact === stored, state: () => ({forgettable: true}),
    dismissible: () => true, dismiss() { stored = null; }, save(_, exact) { stored = exact; },
    observe(_, exact, value) { observations.push({exact, value}); return exact === stored; }, observeUnknown() {}, dispatching() {}};
  const window = {consoleSession: session, reusableIntents: coordinator,
    workflowEditor: {state: {projectId: 'setup', candidateEnabled: true, sourceAvailable: true,
      reusableSource: true, savedSha256: 'a'.repeat(64), dirty: false, sourceDirty: false, conflict: false, saving: false}},
    experimentSetups: {current: locked && {group: 'task', taskId: locked}},
    consoleTask: {tasks: [a, b]}, consoleNavigation: {view: 'run'}, confirm: () => true,
    operationOutcome: {ending: () => null, failed: () => false},
    addEventListener(name, callback) { if (!listeners.has(name)) listeners.set(name, []); listeners.get(name).push(callback); },
    dispatchEvent(event) { for (const callback of listeners.get(event.type) || []) callback(event); }};
  class CustomEvent { constructor(type, options = {}) { this.type = type; this.detail = options.detail; } }
  runInNewContext(source, {window, document: {getElementById: element, createElement: node, querySelector: () => element('label'), hidden: false},
    CustomEvent, setInterval() {}, crypto: {randomUUID}, location: {origin: 'http://console'}});
  const emit = (type, detail = {}) => window.dispatchEvent(new CustomEvent(type, {detail}));
  const el = id => element('new-run-' + id);
  const click = id => el(id).listeners.click(); // Deliberately invoke even a disabled control's handler.
  const publish = () => { for (const callback of subscribers) callback(); };
  const reconnect = () => { session.revision++; publish(); };
  const respond = async (value, index = requests.length - 1) => { requests[index].resolve(value); await settle(); };
  const choose = async values => { emit('console-view', {view: 'run'}); await respond({tasks: values}, requests.findLastIndex(row => row.path === 'choices')); };
  const lock = id => { window.experimentSetups.current = id && {group: 'task', taskId: id}; emit('experiment-setup'); };
  const posts = () => requests.filter(row => row.body);
  return {window, session, requests, observations, el, click, emit, publish, reconnect, respond, choose, lock, posts};
}
function reviewValue(task = 'task-a') {
  return {selection: {task_id: task, expected_source_sha256: 'a'.repeat(64)}, devices: [], environment_names: [], read_only: []};
}
async function assertBlocked(h, reason) {
  assert.equal(h.el('review').disabled, true);
  assert.equal(h.el('prepare').disabled, true);
  assert.match(h.el('prerequisites').textContent, reason);
  const count = h.posts().length;
  void h.click('review'); await h.click('prepare');
  assert.equal(h.posts().length, count, 'disabled handlers cannot send a new request');
  assert.equal(h.window.newRunGate.ready, true, 'public gate remains editor readiness');
}

test('B selected -> locked missing-root A clears hidden B and prevents wrong-task POST', async () => {
  const h = harness(); await h.choose([a, b]);
  h.el('task').value = b.task_id; h.emit('experiment-setup');
  assert.equal(h.el('review').disabled, false);
  h.lock(a.task_id);
  assert.equal(h.el('task').value, '', 'old eligible task must not remain under A');
  assert.equal(h.el('task').hidden, true);
  assert.equal(h.el('task-fact').textContent, 'Task: Task A');
  await assertBlocked(h, /Task A.*Workflow runs folder.*reusable_runs_root/);
  assert.equal(h.posts().length, 0);
});

test('initial locked A recovers after configured root is reloaded, using A in actual review POST', async () => {
  const h = harness({locked: a.task_id}); await h.choose([a, b]);
  await assertBlocked(h, /Task A.*reusable_runs_root/);
  h.reconnect();
  await assertBlocked(h, /loading or unavailable/);
  await h.respond({tasks: [enabledA, b]});
  assert.equal(h.el('task').value, a.task_id);
  assert.equal(h.el('review').disabled, false);
  void h.click('review');
  assert.equal(h.posts()[0].body.task_id, a.task_id);
  await h.respond(reviewValue());
  assert.equal(h.el('prepare').disabled, false);
});

test('pending, disconnected and failed choices do not treat cached missing root as authoritative', async () => {
  const h = harness({locked: a.task_id});
  h.emit('console-view', {view: 'run'});
  await assertBlocked(h, /loading or unavailable/);
  h.requests.at(-1).reject(new Error('offline')); await settle();
  await assertBlocked(h, /loading or unavailable/);
  h.session.connected = false; h.session.revision++; h.publish();
  assert.match(h.el('prerequisites').textContent, /Connect to prepare/);
  assert.equal(h.el('review').disabled, true);
  h.session.connected = true; h.reconnect();
  await assertBlocked(h, /loading or unavailable/);
  await h.respond({tasks: [enabledA]});
  assert.equal(h.el('review').disabled, false, 'fresh eligible A supersedes stale cached A');
});

test('successful absent/empty choices are definitive and cannot borrow cached task metadata', async () => {
  const h = harness({locked: a.task_id}); await h.choose([b]);
  await assertBlocked(h, /Task A is no longer configured/);
  h.lock(null); h.reconnect(); await h.respond({tasks: []});
  await assertBlocked(h, /No task is configured/);
});

test('superseded choices and review replies cannot enable preparation after setup/editor changes', async () => {
  const h = harness({locked: a.task_id}); h.emit('console-view', {view: 'run'}); const old = h.requests.length - 1;
  h.reconnect(); await h.respond({tasks: [a, b]});
  await h.respond({tasks: [enabledA, b]}, old);
  await assertBlocked(h, /Task A.*reusable_runs_root/);
  h.lock(b.task_id); void h.click('review'); const review = h.requests.length - 1;
  h.lock(a.task_id); await h.respond(reviewValue(b.task_id), review);
  await assertBlocked(h, /Task A.*reusable_runs_root/);
  assert.equal(h.el('details').textContent, '', 'old review must not render under A');
  h.lock(b.task_id); void h.click('review'); const previousProject = h.requests.length - 1;
  h.window.workflowEditor.state = {...h.window.workflowEditor.state, projectId: 'other'};
  h.emit('workflow-editor-state', h.window.workflowEditor.state);
  await h.respond(reviewValue(b.task_id), previousProject);
  assert.equal(h.el('prepare').disabled, true, 'old project review is fenced');
});

test('retained B owns display and observation while setup A lacks root; Forget returns to A gate', async () => {
  const stored = {project: 'setup', payload: {selection: {task_id: b.task_id, run_name: 'kept', preparation_operation_id: randomUUID()}}};
  const h = harness({locked: a.task_id, stored});
  assert.equal(h.requests[0].path, 'operations/' + stored.payload.selection.preparation_operation_id);
  await h.respond({kind: 'prepare_reusable', state: 'unknown'});
  await h.choose([a]); // B no longer offered for new preparations, but the retained operation survives.
  assert.equal(h.el('task').value, b.task_id);
  assert.equal(h.el('task-fact').textContent, 'Task: Task B');
  assert.match(h.el('prerequisites').textContent, /current setup uses task "Task A".*retained preparation keeps task "Task B".*Start over.*current setup's task/);
  await h.respond({kind: 'prepare_reusable', state: 'unknown'}); // Finish Run-entry observation.
  assert.equal(h.el('check').disabled, false);
  assert.equal(h.el('dismiss').disabled, false);
  void h.click('check');
  assert.equal(h.requests.at(-1).path, 'operations/' + stored.payload.selection.preparation_operation_id);
  await h.respond({kind: 'prepare_reusable', state: 'unknown'});
  assert.equal(h.observations.length, 3);
  assert.equal(h.posts().length, 0);
  await h.click('retry');
  assert.equal(h.posts().at(-1).body.selection.task_id, b.task_id, 'Retry keeps the retained task');
  assert.equal(h.posts().at(-1).body.selection.preparation_operation_id, stored.payload.selection.preparation_operation_id);
  await h.respond({kind: 'prepare_reusable', state: 'unknown'});
  await h.click('dismiss');
  assert.equal(h.el('task').value, '');
  assert.equal(h.el('task-fact').textContent, 'Task: Task A');
  await assertBlocked(h, /Task A.*reusable_runs_root/);
  assert.doesNotMatch(h.el('prerequisites').textContent, /retained preparation/);
});

test('retained task explanation follows actual binding, not the selected console task', () => {
  const stored = {project: 'setup', payload: {selection: {task_id: b.task_id, run_name: 'kept', preparation_operation_id: randomUUID()}}};
  const h = harness({locked: a.task_id, stored});
  const original = JSON.stringify(stored);
  h.window.consoleTask.selectedId = b.task_id;
  h.lock(a.task_id);
  assert.match(h.el('prerequisites').textContent, /current setup uses task "Task A".*keeps task "Task B"/);
  h.window.consoleTask.selectedId = a.task_id;
  h.lock(b.task_id);
  assert.equal(h.el('prerequisites').textContent, 'This run uses the task and name below; start over to change them.');
  h.lock(a.task_id);
  assert.match(h.el('prerequisites').textContent, /current setup uses task "Task A".*keeps task "Task B"/);
  assert.equal(JSON.stringify(stored), original, 'binding changes preserve the recorded task, name and operation id');
  assert.equal(h.posts().length, 0, 'binding refresh only changes presentation');
  h.session.connected = false; h.publish();
  assert.equal(h.el('prerequisites').textContent, 'Connect to prepare a run.');
});

test('retained explanation needs known current binding and falls back to task ids', () => {
  const stored = {project: 'setup', payload: {selection: {task_id: 'removed-b', run_name: 'kept', preparation_operation_id: randomUUID()}}};
  const h = harness({stored});
  for (const binding of [null, {group: 'other', taskId: a.task_id}, {group: 'task'}, {group: 'task', taskId: ''}]) {
    h.window.experimentSetups.current = binding;
    h.emit('experiment-setup');
    assert.equal(h.el('prerequisites').textContent, 'This run uses the task and name below; start over to change them.');
  }
  h.lock('removed-a');
  assert.match(h.el('prerequisites').textContent, /current setup uses task "removed-a".*keeps task "removed-b"/);
  assert.equal(h.el('task-fact').textContent, 'Task: removed-b');
  assert.equal(h.posts().length, 0);
});

test('setup lock survives missing cached metadata and stale hidden-selector changes', async () => {
  const h = harness({locked: a.task_id}); h.window.consoleTask.tasks = [];
  h.emit('experiment-setup');
  assert.equal(h.el('task-fact').textContent, 'Task: task-a');
  assert.equal(h.el('task').hidden, true, 'task identity does not depend on cached metadata');
  await h.choose([enabledA, b]);
  assert.equal(h.el('task').value, a.task_id);
  h.el('task').value = b.task_id; h.el('task').listeners.change();
  await assertBlocked(h, /does not match this experiment setup/);
  h.emit('experiment-setup');
  assert.equal(h.el('task').value, a.task_id);
  assert.equal(h.el('review').disabled, false);
});
