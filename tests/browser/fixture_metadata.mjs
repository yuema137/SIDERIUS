/** Startup protocol shared with fixture_metadata.py; ordinary stdout is never metadata. */
import {createInterface} from 'node:readline';
import {StringDecoder} from 'node:string_decoder';

const marker = 'SIDERIUS_BROWSER_METADATA ';
const stderrTailCodepoints = 4096; // diagnostic retention, not a fixture result-size limit

/** @param {import('node:child_process').ChildProcess & {stdout: import('node:stream').Readable}} child
 * @param {{timeoutMs?: number}} options
 * @returns {Promise<Record<string, any>>}
 */
export function waitForMetadata(child, {timeoutMs = 30000} = {}) {
  return new Promise((resolve, reject) => {
    const stderr = child.stderr;
    const decoder = new StringDecoder('utf8');
    let stderrTail = '';
    function onStderr(chunk) {
      const text = decoder.write(typeof chunk === 'string' ? Buffer.from(chunk) : chunk);
      stderrTail = [...stderrTail, ...text].slice(-stderrTailCodepoints).join('');
    }
    stderr?.on('data', onStderr);
    const lines = createInterface({input: child.stdout});
    const timer = setTimeout(() => finish(new Error('Fixture metadata startup timeout')), timeoutMs);
    function finish(error, metadata) {
      clearTimeout(timer);
      lines.removeAllListeners();
      lines.close();
      child.off('error', onError);
      child.off('close', onClose);
      stderr?.off('data', onStderr);
      // Keep draining logs so a live server cannot block on a full stdout pipe.
      child.stdout.resume();
      if (error) {
        if (stderrTail) error.message += '\nFixture stderr tail:\n' + stderrTail;
        reject(error);
      }
      else resolve(metadata);
    }
    function onError() { finish(new Error('Fixture failed to start')); }
    function onClose(code, signal) { finish(new Error(`Fixture closed before metadata (${code ?? signal})`)); }
    function onLine(line) {
      if (!line.startsWith(marker)) return;
      let metadata;
      try { metadata = JSON.parse(line.slice(marker.length)); }
      catch { finish(new Error('Fixture emitted malformed metadata JSON')); return; }
      if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) {
        finish(new Error('Fixture metadata must be an object')); return;
      }
      finish(null, metadata);
    }
    lines.on('line', onLine);
    lines.once('close', () => finish(new Error('Fixture stdout ended before metadata')));
    child.once('error', onError);
    child.once('close', onClose);
    if (child.exitCode !== null || child.signalCode !== null) onClose(child.exitCode, child.signalCode);
  });
}
