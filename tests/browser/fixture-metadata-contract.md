# Browser fixture startup metadata

Scope: streaming startup records for Python console and offline-provider fixtures
in tests/browser. Production console output and completed-command JSON interfaces
(setup, headless, recover, preparation and inspection) are outside this protocol.

Owners: fixture_metadata.py::emit_metadata serializes a mapping to one flushed
stdout line with the exact prefix `SIDERIUS_BROWSER_METADATA ` and a JSON object.
fixture_metadata.mjs::waitForMetadata consumes that record from a child process.
Payload keys remain fixture-specific (`origin`, `token`, `endpoint`, source paths,
expected results); the transport does not infer readiness from any payload keys.
Attach the reader immediately after spawning, before awaiting other work.

The reader ignores all unmarked lines, including valid JSON. Node readline
handles chunk boundaries and CRLF. A marked malformed JSON value or non-object
payload rejects the startup promise. EOF, spawn failure, process close and startup
timeout also reject it. The default timeout is 30 seconds; existing explicit
harness deadlines remain caller options. Successful metadata receipt is not an
HTTP readiness probe; existing harness readiness checks remain responsible.

On success or failure, remove reader/process listeners and clear its timer. Keep
stdout draining so later logs cannot block the server. The caller owns process
termination and lifetime stderr logging. While waiting, the reader retains the
latest 4096 decoded Unicode codepoints of piped stderr and appends that tail to
startup errors without changing their existing prefixes. This is a diagnostic
retention limit, not a fixture-result or scientific-data bound. No stderr means
no suffix; successful metadata objects are unchanged.

A local UTF-8 decoder preserves characters split across chunks; truncation never
splits a complete codepoint. The reader does not change the stream's encoding,
and removes only its own stderr listener on every terminal path. Existing caller
listeners keep their original chunks and ownership. A missing stderr pipe is
supported. Only complete decoded characters received while waiting are included:
an unfinished trailing UTF-8 prefix is omitted, and later stderr cannot change a
settled error. EOF rejection does not wait for stderr drain/close, so a complete
traceback is not promised. The startup deadline is unchanged. Transport errors
do not echo stdout or metadata payloads because they may contain fixture tokens.

Validation: fixture_metadata_test.mjs exercises noisy stdout, an unmarked JSON
decoy, a chunked CRLF record, malformed JSON, non-object JSON, EOF, timeout, spawn
failure, listener cleanup and the Python emitter. It also checks real Node/Python
stderr receipt before controlled EOF/malformed-marker failures, a prebuffered
timeout, bounded split-Unicode tails, partial UTF-8, late/absent stderr and caller
listener ownership. Readiness observations do not consume the buffered bytes;
the test installs both readers before resuming the pipe. Test children have
bounded owned termination/reaping. These focused checks require no browser.
All migrated witnesses must also run against their corresponding emitters; no UI
assertions are weakened. This diagnostic change migrates no caller or emitter.
