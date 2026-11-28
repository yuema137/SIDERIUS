/** Regression witness for noisy/chunked startup and bounded metadata failures; no browser needed. */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {EventEmitter, once} from 'node:events';
import {PassThrough} from 'node:stream';
import {setTimeout as delay} from 'node:timers/promises';
import {waitForMetadata} from './fixture_metadata.mjs';

const testWaitMs = 2000;
const ready = 'SIDERIUS_STDERR_READY\n';
const diagnostic = 'distinct startup traceback\n' + ready;
const bounded = (promise, label) => Promise.race([promise,
  delay(testWaitMs, null, {ref: false}).then(() => { throw new Error(label); })]);

async function reap(child, exited) {
  if (!child.pid) return;
  if (child.exitCode === null && child.signalCode === null) child.kill();
  try { await bounded(exited, 'owned fixture did not exit'); }
  catch (error) {
    child.kill('SIGKILL');
    await bounded(exited, 'owned fixture did not exit after SIGKILL');
    throw error;
  }
}
async function runChild(executable, args, verify) {
  const child = spawn(executable, args, {stdio: ['pipe', 'pipe', 'pipe']});
  const exited = new Promise(resolve => child.once('exit', resolve));
  const onError = () => {}; // readiness may precede the metadata reader's error listener
  child.on('error', onError);
  try {
    await verify(child);
    child.off('error', onError);
    assert.equal(child.listenerCount('error'), 0);
    assert.equal(child.listenerCount('close'), 0);
  } finally {
    child.off('error', onError);
    await reap(child, exited);
  }
}
async function check(script, verify, timeoutMs = testWaitMs) {
  await runChild(process.execPath, ['-e', script], child =>
    verify(waitForMetadata(child, {timeoutMs})));
}

await check(`
  console.log('[PluginLoader] informational output');
  console.log('{"origin":"unmarked-decoy"}');
  process.stdout.write('SIDERIUS_BROWSER_META');
  setTimeout(() => process.stdout.write('DATA {"origin":"fixture","label":"雪"}\\r\\n'), 20);
  setInterval(() => {}, 1000);
`, async result => assert.deepEqual(await result, {origin: 'fixture', label: '雪'}));
await check(`console.log('SIDERIUS_BROWSER_METADATA {broken');`, result =>
  assert.rejects(result, /malformed metadata JSON/));
await check(`console.log('SIDERIUS_BROWSER_METADATA []');`, result =>
  assert.rejects(result, /must be an object/));
await check(`console.log('only noise');`, result =>
  assert.rejects(result, /before metadata/));
await check(`setInterval(() => {}, 1000);`, result =>
  assert.rejects(result, /startup timeout/), 50);
const missing = spawn('/nonexistent-siderius-metadata-fixture', [], {stdio: ['pipe', 'pipe', 'pipe']});
await assert.rejects(waitForMetadata(missing), /failed to start/);
// Exercise the actual Python producer, including stdout written before its import.
await runChild(process.env.EDITOR_PYTHON, ['-c',
  'print("startup noise", flush=True); from tests.browser.fixture_metadata import emit_metadata; emit_metadata({"endpoint": "offline"})'],
async python => assert.deepEqual(await waitForMetadata(python), {endpoint: 'offline'}));

function receivedMarker(stream) {
  return new Promise((resolve, reject) => {
    let tail = '';
    const timer = setTimeout(() => finish(new Error('stderr receipt precondition failed')), testWaitMs);
    const onData = chunk => {
      tail = (tail + chunk.toString()).slice(-ready.length);
      if (tail === ready) finish();
    };
    const onEnd = () => finish(new Error('stderr ended before receipt precondition'));
    function finish(error) {
      clearTimeout(timer);
      stream.off('data', onData); stream.off('end', onEnd);
      if (error) reject(error); else resolve();
    }
    stream.on('data', onData); stream.once('end', onEnd);
  });
}
async function stderrCase(executable, args, verify, timeoutMs = testWaitMs) {
  await runChild(executable, args, async child => {
    child.stderr.pause();
    // Non-consuming readiness: buffered bytes must remain for the metadata reader.
    await once(child.stderr, 'readable', {signal: AbortSignal.timeout(testWaitMs)});
    assert.ok(child.stderr.readableLength > 0, 'stderr must be buffered before starting its timeout');
    const result = waitForMetadata(child, {timeoutMs});
    result.catch(() => {}); // the rejection is asserted after the receipt prerequisite
    const received = receivedMarker(child.stderr);
    child.stderr.resume();
    await received;
    await verify(result, child);
    assert.equal(child.stderr.listenerCount('data'), 0);
  });
}
const script = action => `process.stderr.write(${JSON.stringify(diagnostic)});
  process.stdin.once('data', () => { ${action} });`;
await stderrCase(process.execPath, ['-e', script('process.exit(7);')], async (result, child) => {
  child.stdin.end('continue\n');
  await assert.rejects(result, error => {
    assert.match(error.message, /before metadata/);
    assert.ok(error.message.includes(diagnostic));
    return true;
  });
});
await stderrCase(process.execPath, ['-e', script(`
  console.log('{"token":"NEVER_ECHO_STDOUT"}');
  console.log('SIDERIUS_BROWSER_METADATA {broken');`)], async (result, child) => {
  child.stdin.end('continue\n');
  await assert.rejects(result, error => {
    assert.match(error.message, /^Fixture emitted malformed metadata JSON/);
    assert.ok(error.message.includes(diagnostic));
    assert.ok(!error.message.includes('NEVER_ECHO_STDOUT'));
    return true;
  });
});
await stderrCase(process.execPath, ['-e', script('')], result =>
  assert.rejects(result, error => {
    assert.match(error.message, /^Fixture metadata startup timeout/);
    assert.ok(error.message.includes(diagnostic));
    return true;
  }), 50);
await stderrCase(process.env.EDITOR_PYTHON, ['-c',
  'import sys, traceback\ntry:\n raise RuntimeError("python fixture startup")\nexcept RuntimeError:\n traceback.print_exc()\n' +
  `sys.stderr.write(${JSON.stringify(ready)}); sys.stderr.flush(); sys.stdin.readline()`], async (result, child) => {
  child.stdin.end('continue\n');
  await assert.rejects(result, error => {
    assert.match(error.message, /before metadata/);
    assert.ok(error.message.includes('Traceback (most recent call last):'));
    assert.ok(error.message.includes('RuntimeError: python fixture startup'));
    return true;
  });
});

function streams(stderr = new PassThrough()) {
  return Object.assign(new EventEmitter(), {stdout: new PassThrough(), stderr, exitCode: null, signalCode: null});
}
{
  const child = streams(), chunks = [];
  const caller = chunk => chunks.push(chunk);
  child.stderr.on('data', caller);
  const result = waitForMetadata(child);
  child.stderr.write(Buffer.from('startup note'));
  child.stdout.write('SIDERIUS_BROWSER_METADATA {"origin":"same","token":"private"}\n');
  assert.deepEqual(await result, {origin: 'same', token: 'private'});
  assert.deepEqual(child.stderr.listeners('data'), [caller]);
  child.stderr.write(Buffer.from('later note'));
  assert.deepEqual(chunks.map(chunk => chunk.toString()), ['startup note', 'later note']);
  assert.ok(chunks.every(Buffer.isBuffer), 'reader must not change the caller stream encoding');
  child.stdout.destroy(); child.stderr.destroy();
}
{
  const child = streams();
  const result = waitForMetadata(child);
  const text = 'FIRST\n' + '🙂雪'.repeat(3000) + '\nLATEST_MARKER';
  const bytes = Buffer.from(text), cuts = [0, 8, 9, 100, 8191, bytes.length - 1, bytes.length];
  for (let i = 1; i < cuts.length; i++) child.stderr.write(bytes.subarray(cuts[i - 1], cuts[i]));
  child.emit('close', 17, null);
  await assert.rejects(result, error => {
    const tail = [...text].slice(-4096).join('');
    assert.equal(error.message, 'Fixture closed before metadata (17)\nFixture stderr tail:\n' + tail);
    assert.ok(!error.message.includes('\ufffd'));
    return true;
  });
  assert.equal(child.stderr.listenerCount('data'), 0);
  child.stdout.destroy(); child.stderr.destroy();
}
{
  const child = streams();
  const result = waitForMetadata(child);
  child.stderr.write(Buffer.from('complete🙂'));
  const unfinished = Buffer.from('雪');
  child.stderr.write(unfinished.subarray(0, 2));
  child.stdout.end();
  const error = await result.catch(error => error);
  assert.equal(error.message, 'Fixture stdout ended before metadata\nFixture stderr tail:\ncomplete🙂');
  child.stderr.write(unfinished.subarray(2));
  child.stderr.write(Buffer.from('late stderr'));
  assert.ok(!error.message.includes('late stderr'));
  assert.equal(child.stderr.listenerCount('data'), 0);
  child.stderr.destroy();
}
{
  const child = streams(null), result = waitForMetadata(child);
  child.emit('close', null, 'SIGTERM');
  await assert.rejects(result, {message: 'Fixture closed before metadata (SIGTERM)'});
  child.stdout.destroy();
}
console.log('PASS metadata: original protocol, owned child reaping, controlled stderr failures, Python traceback, Unicode tail, partial UTF8, caller listeners and nullable stderr');
