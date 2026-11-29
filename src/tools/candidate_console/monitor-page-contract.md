# Monitor page contract

This contract owns operation selection, read-only status/results/logs/usage and
Monitor's delegated control requests. Native operations and worker owners decide
admission, effects, receipts and cleanup; a request acknowledgement is not its
effect. The console shares its [HTTP boundary](console-contract.md#http-boundary),
[session and routing](console-contract.md#persistent-views-routing-and-session),
[host ledger](console-contract.md#host-reservation-ledger-b3-4c) and
[safe diagnostics](console-contract.md#preparation-refusal-and-parent-failure-diagnostics).
The [Run contract](run-page-contract.md) owns preparation and explicit launch;
[Task](task-page-contract.md), [Editor](editor-contract.md) and
[Settings](settings-page-contract.md) retain their own responsibilities.
Backend `cancellable` determines Stop run eligibility, including eligible queued
work. Boundary Stop/Pause/Resume are authored-loop actions; native chains expose
neither console cancellation nor console Resume. Recorded examples and lifecycle
completion do not establish scientific validity or billing completeness.

## Reported-token monitor

`CandidateConsole.tokens(UUID)` calls the public `read_operation_tokens` adapter,
which binds admitted request, native nonce and operation integrity before reading
usage. The authenticated GET accepts only operation UUID, no browser workspace
path or task choice. Preparation returns explicit not-applicable; native publication
pending returns unavailable and recovers on later reads. Identity corruption
returns sanitized integrity failure before ledger access. Unknown wrapper process
observation alone does not hide valid token evidence. Token data contains no raw
ledger rows/extras/components, credentials, prompts or receipt paths.

The existing visible-page two-second poll reads tokens independently of status/log
success. Snapshot rows replace the table; failed reads retain only the selected
operation's last table with a stale label. Operation selection clears the previous
table immediately, and the existing monitor epoch fences delayed responses.
Null fields show Unavailable; reported zero remains 0, with independent missing
counts in input/output/total cells. Partial evidence and read/last-valid-usage UTC
are separate labels. Model identities use textContent inside a responsive,
keyboard-focusable scrolling table. The fixed coverage note always remains visible.
No additional poller, persisted snapshot, cursor or billing authority is added.

The native [projection contract](../candidate_worker/candidate-worker-contract.md#reported-token-read-projection)
owns arithmetic, quality, limits and evidence semantics. Focused HTTP tests prove
route reachability, auth/Host/Origin/UUID checks before reader entry, no-store/CSP
and sanitized failures. The browser harness adds null/partial/stale token views,
replacement polling, token-only failure isolation and old-run epoch fencing.

## Verified graph tuning results

`CandidateConsole.graph_results(UUID)` delegates to
`graph_results.read_graph_results`. It calls `read_operation` (which already runs
`verify_candidate_records`, including `verify_graph_trace`/`verify_loop`) and
`lookup_operation_request`; it adds no admission, scoring, ranking or reduction
policy. Operation status semantics are unchanged; `StatusView.loop` is described
under [Authored loop Stop and state](#authored-loop-stop-and-state).

- `available=false` unless the snapshot state is `completed`, its receipt is a
  `CandidateRunReceipt` with `graph_trace` or `loop_trace`, and the admitted
  submission is a `CandidateOperation`, or a `CandidateLoopResumeOperation` whose
  root candidate comes from `candidate_operations.loop_root_operation` (immutable
  predecessor records only). A paused or resumed segment therefore lists every body
  that `verify_loop(root request, root launch.json, segment receipt)` accepts up to
  that segment's own receipt. Fixed (non-graph) candidates, active,
  failed or integrity-unknown operations return `available=false` with no bodies.
- Bodies: a standalone graph yields its one receipt. A loop yields exactly the body
  receipts returned by `verify_loop(request, launch.json receipt, receipt)`, in
  verified iteration order (`iteration` = 1-based position). A loop with no
  verified completed-body index (`attempted_iterations == 0`) returns `available=false`
  with no bodies. Body membership is never inferred from directory names.
- Per body, the tuning node is the declared `execution_families(...).tuning`
  node in that body's `graph_trace`. Only `state == "succeeded"` reads a record:
  its `record_sha256` is re-checked with `record_digest`, then the file is validated
  as JSON and against the `HyperparamTuningOutput` schema. Any other state returns
  `result=null` (no score, even if a record file exists).
- `skipped`: every node of that body's verified `graph_trace.nodes` in state
  `skipped`, in declaration order, as `GraphSkippedNode(node_id, reason)` (for a
  `native-routed-candidate/v1` run: the arm a route decision did not select,
  `route_not_selected`). A skipped node is not run and is never shown as a failure;
  a skipped tuner has `tuning_state="skipped"` and `result=null`. The field is
  omitted when empty, so unrouted projections keep their bytes.
- `outcome` (only with a `result`): `graph_results.tuner_outcome(result)`, one plain
  summary from the tuner record's status, termination reason, completed tuning rounds and
  attempts. `completed_rounds == 0` always reads "No tuning round completed: …"
  whatever the status; the word "Completed" is used only for tuner status
  `completed` with at least one tuning round. `tuning_state` reports node execution only.
  Normal completion has no redundant "ended by completed" suffix. Other endings
  name the failure limit, validity gate, data scope violation or infrastructure check
  in plain language. `admission_refusal_reason` copies only the verified output's
  `environment_admission_refusal.reason`; when present the outcome appends
  "Training could not start: <reason>" (safe text DOM, never HTML).
- `GraphRunSummary` is the path-free subset of `RunView`: run name, model type,
  status, termination reason, times, completed rounds, total attempts, `metric`,
  `metric_source`, `ranking_refusal`, declared secondary metric identities, the
  tuner's own `RunHeadline` and `status_counts`. `source_path`, provenance,
  storage/record paths, raw `all_records`/attempts and failure detail are absent.
- Failures: a missing tuning node, missing record identity, changed digest,
  unreadable/invalid/schema-invalid record, or a refused loop re-verification raises
  `OperationFailure("integrity", ...)` → HTTP 409 with the generic sanitized
  message; an unknown operation is 404.

Monitor: `graph-results-monitor.js` owns `window.renderGraphResults` and the
`#graph-results-observation` section. `app.js` requests the route once per
selected operation inside the existing poll, only for `kind` in `candidate` / `candidate_loop_resume` and
`state == "completed"`; the existing monitor epoch fences replies and selection
clears the section. 404/409 are final for that selection; other failures retry on
the next existing poll. Each body is its own section (`Iteration N` for several
bodies) whose stage label comes from `editorCapabilityPresentation.label("tuning")`
(`Train & tune`): the facts list shows `Train & tune node execution` (the
`tuning_state`) and, when present, `Train & tune outcome` (the `outcome`). A body with `skipped` nodes adds one muted line
"Skipped, not run: <node> (<reason>), ...". No cross-body score or ordering is
computed or displayed; route decision details (observable values, case) are
B1-PR6 monitor work.
Non-integer numbers are display-rounded by `number-format.js` (up to four
decimals; four significant digits for magnitudes below 1e-3 or from 1e9); the
exact reported value stays in the cell's tooltip. Stop-condition values in the
loop state are rounded the same way, with exact values in its tooltip. Stored and
transported values are unchanged.

Witnesses: `test_console_graph_results_reuse_native_run_report_without_paths`
(native graph record vs `project_run`, no path, failed stage has no score, changed
record refused), `test_console_graph_results_list_the_skipped_arm` (routed body:
skipped fallback arm listed, tuning result still projected),
`test_two_native_bodies_preserve_advice_and_verify_feedback`
(two loop bodies in verified order, refused body → integrity) and
`tests/browser/graph_results_monitor.mjs` (synthetic GET-only two-body render).
Provider and tuner effects are offline doubles; these establish projection, not
scientific training. No public paired prepared/completed example exists yet.

## Authored loop Stop and state

`StatusView.loop` is present only for an authored-loop `candidate` or
`candidate_loop_resume` segment. `final_iteration` comes from the root candidate's
declaration (`candidate_operations.loop_root_operation`, which follows immutable
`predecessor_operation_id` records, never directories) and `attempted_iterations`
only from this segment's native receipt `loop_trace` (`null` while no receipt
exists; counts are cumulative over the run). `stop_reason` is the receipt's
verified `loop_trace.stop_reason`, present only when a declared stop condition
completed the loop early; Monitor renders it in plain words ("Research loop
stopped early after iteration 3 of up to 5: accuracy reached 0.9 (threshold 0.85,
higher is better; best at iteration 3)", "… no improvement for 2 iterations …", or "… the judge
decided to stop") from the existing status poll, with recorded values unrounded.
`input_request` is the receipt's verified `loop_trace.input_request`
(`LoopInputRequest{reason, summary}`), present only when a declared
`on_met="request_input"` condition paused the loop ("Pause and ask me"); omitted
otherwise, so other loops' status bytes are unchanged. It is projected unchanged;
its meaning and readback belong to the worker contract ("Condition input pause").
Monitor renders a populated `summary.what_was_tried` in the pause card as text:
retained count, iteration number, proposed model, validation outcome, best valid
score with metric direction, and the tuning stop reason when tuning did not complete,
as a plain label (`TUNING_STOP_LABELS` in `loop-control.js`, one entry per
`HyperparamTuningOutput.termination_reason` other than `completed`; an unknown value
is shown raw). Missing lists keep the previous display. Model names are never inserted as HTML.
`judge_verdicts` (B2-5, read-only; omitted when empty) lists the receipt's verified
`loop_trace.judge_verdicts` in boundary order as `JudgeVerdictView{iteration, decision,
rationale, confidence}`: `decision` is `stop`/`continue`, or `null` for a recorded
abstention; `rationale`/`confidence` are copied from that verdict's judge evidence file,
read by `agent.judge.evidence.read_call_evidence` (digest-checked, inside the run
workspace) and left `null` for an abstention or an unreadable/foreign file, which never
fails the status read. Monitor lists them under the loop state (`#loop-judge`) as
"Judge after iteration N: stop · <rationale> (confidence …)". The receipt's body
numbers (`attempted_iterations`, `stop_reason.iteration` and its incumbent
iterations) are whole-run indices, so a resumed segment's line says "Iteration numbers
count the whole run, including earlier segments." The console never
infers per-body progress from an active process. `stop_requested` and
`pause_requested` (status only; `false` in the operation list) are read by
`candidate_operations.loop_control_requests` from the worker's own durable markers
with the worker's scoping: Stop is run-wide (`candidate_run/stop.json`), Pause belongs
to this operation's segment only (root `candidate_run/pause.json` or
`continuations/<segment>/pause.json`). They report recorded requests, never their
effect; the receipt still decides whether a Stop or Pause took effect. Monitor renders
the Stop/Pause controls from these fields, so a reload or another tab shows a pending
Stop and hides Pause once a Stop is recorded. Fixed and non-candidate
operations omit the field. `StatusView.successor_operation_id` forwards the
operations readback for a segment that a Resume has continued; the segment keeps
its own receipt.

An authored-loop observation with `state="unknown", reason="loop_process_exiting"`
reports that the wrapper exited but its remaining processes are not confirmed
stopped. Monitor keeps the outcome unresolved, offers no End or Resume, and does
not classify it as terminal/failed.

For an authored-loop root or resume operation with `state="operation_failed"` and
`reason="loop_process_exited"`, Monitor says the worker was interrupted without a
result and that no final iteration count is available. A resumed segment directs the
operator to the paused predecessor to end the loop once worker processes have
stopped; a root explains that new work may start once those processes stop. It does
not promise a future receipt or offer Resume again. The operations owner projects
`reason="loop_successor_failed"` on the verified paused predecessor only after
the abandoned successor's sessions ended. Monitor preserves the successor link
and shows **End loop here**, while hiding **Review resume** and **Resume loop**.
The Stop endpoint rechecks recovery under the store lock. After the run-wide Stop
is recorded, Monitor says the loop was ended after the resumed segment was
interrupted; the historical paused receipt remains unchanged. No status schema
or endpoint is added. `tests/browser/dead_loop_successor.mjs` executes these
renderers with an in-memory DOM/API to check the controls, request and wording.

`CandidateConsole.request_loop_stop(UUID)` delegates once to
`candidate_operations.request_loop_stop`, which owns admission, identity checks,
idempotency and the write-once marker. HTTP POST `/api/operations/{UUID}/loop-stop`
passes the ordinary mutation boundary (bearer token, exact Origin, JSON content
type, 256 KiB limit) and accepts only the empty JSON object. Success returns
`{"operation_id": UUID, "outcome": "requested"}`; it means the request was
recorded, never that the loop stopped. The active body completes; the final
iteration or a native failure may still end the loop first. Refusals: unknown
operation 404; `kind` (not an authored candidate loop), `not_ready` (required root
inputs are unavailable without contradictory retained evidence) and `not_running`
(terminal or not confirmed running)
409 with route-local fixed messages; `not_ready` asks the operator to inspect status and
evidence before retrying and does not assert that the workspace was never claimed.
The [operations contract](../candidate_operations/candidate-operations-contract.md#authored-completed-boundary-pauseresume)
owns missing-input classification and its proof limits. `loop_end` (a paused tail
that cannot be ended)
409 with the owner's message forwarded verbatim; `integrity` and others 409 with the generic
message. Native detail and paths are never echoed. A repeated POST after the
Stop marker exists replays the recorded request and returns 200 `requested`
even when the loop has since become terminal (the backend replays the marker
before its running check); a 200 is therefore an idempotent acknowledgement,
never evidence that the loop is still running.

For an exited, verified paused tail, the same route records Stop after the
operations owner checks its clean pause and either absence of a successor or the
verified abandoned-successor recovery above under the admission lock. No receipt
is rewritten and no new operation/status is invented. Other existing successors
refuse the request; a Stop recorded first blocks Resume.

Monitor: `loop-control.js` owns `window.renderLoopControl` and
`#loop-control`, rendered from each existing status poll (no extra polling).
**Stop at next boundary** is shown only for a status with `loop` (root or resumed
segment), state `active` and no receipt. A click disables the button for the pending request, so
one click sequence issues one POST; after acknowledgement the button is hidden and
the state reads "Stop requested … Not yet stopped." until a receipt arrives. A
receipt `stopped` reads "stopped at a completed iteration boundary after N of M
iterations"; `completed` reads "finished after N of M iterations" (and notes that a
requested Stop did not take effect); `paused` is described under Pause and Resume;
other statuses read "ended (status)". The
in-page acknowledgement is held for the selected operation; a recorded Stop also
survives a reload or another tab because Monitor reads `loop.stop_requested`
(above). The receipt remains the authority for whether Stop took effect. Witnesses: `tests/unit/tools/candidate_console/test_loop_stop.py` and
`tests/browser/loop_controls.mjs` (stubbed API). The worker Stop semantics are
witnessed by `candidate_worker/test_finite_loop.py`.

### Pause and Resume

`CandidateConsole.request_loop_pause(UUID)` delegates once to
`candidate_operations.request_loop_pause` (same boundary and body rules as Stop).
Success is `{"operation_id": UUID, "outcome": "requested"}`: requested, never
paused. Pause applies to the selected segment only; a resumed segment is paused by
its own UUID. Refusals: unknown 404; `kind`, `not_ready`, `not_running` 409 with
route-local fixed messages; others the generic message.

`CandidateConsole.review_loop_resume(UUID)` calls `review_loop_resume` and returns
`LoopResumeReview`: the predecessor UUID, the owner's `receipt_digest` as
`expected_receipt_digest`, completed bodies, the root bound and name-only
`credential_readiness` for the root request (no values). `resume_loop` submits
`CandidateLoopResumeOperation` through `submit_operation`. `LoopResumeSelection`
accepts optional `operator_advice`, validated by the worker's `OperatorAdvice`
(invalid advice is a 422 that never echoes the text), and passes it unchanged into
`CandidateLoopResumeRequest.operator_advice`. A retried UUID with different advice is
the owner's `conflict`. If the request UUID is
already admitted it replays with an empty environment before any root or credential
read, so a retry after an unconfirmed outcome returns the same operation. Otherwise
the root's `environment_names` are read from the configured `credential_file` with
the same `credentials` helper as Launch. If that helper refuses, the console checks
the UUID again: an admission during the credential read replays through the owner;
an absent record retains the credentials refusal, and an unreadable record fails
closed with its own error. Under a host ledger a loop whose root
declared no `resources` is reviewed and resumed with the segment's reservation
(see [Loop resume reservation](console-contract.md#host-reservation-ledger-b3-4c)). Refusals on both
routes: `loop_resume`
(not an exited, cleanly paused segment, already continued, terminal, or a stale
digest), `kind`, `not_ready`, `runtime`, `resources_required`,
`run_resources_conflict` and `host_ledger_missing` 409 with route-local fixed messages;
`credentials` 409 carrying missing names only; `busy`/`conflict` use the global
messages. Unknown predecessor 404.

`StatusView.loop.operator_advice` (status and list; omitted when absent) is the
advice the selected resume segment was admitted with
(`candidate_operations.loop_segment_advice`, read from the immutable operation
record). Monitor shows it as "Resumed with your advice: <text>" in `#loop-advice`,
set with `textContent` only.

Monitor shows **Pause at next boundary** beside Stop for an active loop
segment with no receipt; after acknowledgement it reads "Pause requested … Not yet
paused." A `paused` receipt reads "paused at a completed iteration boundary after N of M
iterations" and is resumable, never "ended". A `paused` receipt with `loop.input_request`
instead reads "Waiting for your input." followed by what was met in plain words from
the request (for example "No improvement for 3 iterations (best 0.81 at iteration 4, higher
is better). Paused after iteration 7 of 12."; a judge request adds the rationale of that
boundary's `judge_verdicts` entry), then "Review and resume to continue with iteration
N+1." or "A resumed segment continues this run." with a successor. A recorded
Stop without a successor instead uses the ended display below. The exact recorded
values stay in the state's tooltip. A paused status with `stop_requested` and no successor (either pause kind)
reads "Ended by you at the pause after iteration N." and offers no Resume or End:
the owner refuses a stopped run. This is a terminal display derived from the
paused receipt and durable Stop marker; the native status remains `paused`. Resuming an input
request uses the same reviewed Resume below, including its optional operator advice. Without a successor it offers **Review
resume** (one GET on click, never polled), then **Resume loop**, disabled unless
credentials are ready. **End loop here** is offered beside these actions on a
paused tail that is no longer finishing. End eligibility is independent of Resume:
a verified completed pause can be ended even when the next iteration slot is occupied.
Clean supervision, bound completion and successor-session safeguards still apply.
A refused End renders `End loop was not recorded: <owner message>` in
`#loop-stop-status`; the owner message contains only the reason, avoiding a second
End loop prefix. It remains available for retry without Resume review.
Typed loop admission refusals from submission display the worker owner's profile,
iteration-shape or feedback explanation; they are never relabelled as changed inputs.
It confirms that completed results are
kept and the run cannot resume, then posts `{}` to the existing `loop-stop` route.
Pending Stop and Resume requests disable competing actions. Success triggers a
fresh Monitor read, including its status sentence and observation label; a
reload derives the ended display from the durable marker. An unstopped paused
receipt is labelled "Current status", not "Final status". A continued predecessor
offers End only for the verified abandoned-successor recovery above, never merely
because a descendant later records Stop.

The client generates one request UUID per reviewed digest
and retains it in `localStorage` at
`siderius.loop-resume.v2/<store>/<predecessor>` before the POST. `<store>` is the
opaque operations store id; `<predecessor>` is the lowercase predecessor operation
UUID. The JSON record contains `origin` (`location.origin`),
`expected_receipt_digest` (the reviewed receipt digest), `request_id` (the generated
UUID), optional `operator_advice` (trimmed text, omitted when empty), and optional
`resources` with `expected_review_digest` (the reviewed reservation and its
`review_digest`, omitted without one). Reuse
requires a matching origin and receipt digest. A legacy
`siderius.loop-resume.v1:<UUID>` record with that origin and digest is moved on
first use only when no store-scoped record exists. A retry reuses the record, and the
record is released once status shows the successor. After a review,
`#loop-resume-advice` (a textarea, `maxlength=4000`) is
shown. It is prefilled with the retained record's advice when one exists, otherwise
with this paused segment's own `operator_advice`. The first Resume attempt trims
using Python `str.strip` whitespace (including U+001C–001F and U+0085, excluding
BOM), matching `OperatorAdvice`, and fixes it: the retained record stores the request UUID together with
`operator_advice` (omitted when empty), and the textarea becomes read-only, so a
retry is byte-identical. Pre-admission refusals listed below clear the record and
unlock the textarea. Other 409 errors clear the review but keep the retained request;
transport uncertainty keeps both the review and retained request. Empty advice sends
no `operator_advice` key. If a record from another tab or legacy migration contains
advice different from the typed canonical advice, submission stops before POST,
displays its canonical advice read-only, and explains that a second Resume click
retries the earlier request. Legacy records keep their original body bytes and UUID,
even when canonical display removes edge whitespace. Review also identifies retained
advice as an earlier request's binding.
Host resources for the resumed segment (#1385): the `#loop-resume-resources`
fieldset (`loop-resume-resources-declare`, `-gpu`, `-vram`, `-memory`, `-cpus`,
`-timed`, read and filled by `run-scheduling.js` `readResources(prefix)` /
`fillResources(prefix, value)`, the same rules as the Run lane's panel) is hidden
until a review or Resume is refused `resources_required` (only a console with
`host_ledger` returns it), or a retained record carries `resources`. It is not
gated on `ChoicesView.host_ledger`: a `#monitor/<UUID>` deep link connects through
`GET /api/operations/<UUID>` and never reads `/api/choices`, so
`consoleSession.hostLedger` stays `null` there. While shown, Review
resume sends its declared values as `POST .../loop-resume-review {resources}`
(`GET` otherwise); an invalid value is shown in `#loop-resume-status` and nothing
is sent. The summary appends "Host resources: " and the `describe` sentence of the
echoed reservation. Any fieldset edit discards the review ("Host resources changed.
Review again before resuming."); the fieldset is disabled while a review is pending, so the values sent are the ones shown. The Resume POST sends the
retained `resources`/`expected_review_digest`; once retained, the fieldset is
disabled like the advice textarea and is refilled from the record on re-review.
A Resume refused with 422, or 409 with a code returned before any operation is
claimed (`stale_review`, `resources_required`, `run_resources_conflict`,
`host_ledger_missing`, `host_ledger_required`, `parallel_budget`,
`parallel_budget_required`, `resource_refused`, `parallel_unit_exceeds_capacity`,
`placement_unreachable`, `credentials`, `loop_resume`; the admission owner replays
existing requests, and the console rechecks credential failures as described above), drops
the retained record and unlocks the advice and fieldset. A retained record whose
`resources` differ from a newer successful review never overrides it silently: the
client reads `GET /api/operations/<retained request_id>`; only `unknown_operation`
drops the record (the newer review stands, with a new UUID on Resume). A readable
operation keeps the record and its values, shown with "A Resume with other host
resources was already admitted; Resume reconnects to it."; any other error refuses
the review. On success the monitor selects the resumed
segment, which reads "Resumed segment." and shows Stop and Pause while active and
its per-body results once completed. A continued predecessor shows "Continued by
<UUID>" (a Slow-control link) and no Resume. Witnesses:
`tests/unit/tools/candidate_console/test_loop_pause_resume.py`, the console
projections in `candidate_worker/test_loop_resume.py` (real two-segment store), and
`tests/browser/loop_controls.mjs` (stubbed API).

## Stop run (operator cancel)

`CandidateConsole.cancel_operation(UUID)` delegates once to
`candidate_operations.request_cancel`, which owns kind/terminal/liveness admission,
idempotency, the write-once `cancel.json` intent and the child-enforced group
termination ([operations contract](../candidate_operations/candidate-operations-contract.md#cancel-an-active-candidate-operation)).
HTTP POST `/api/operations/{UUID}/cancel` passes the ordinary mutation boundary
and accepts only the empty JSON object (`OperationCancelSelection`). Success returns
`OperationCancelAcknowledgement` `{"operation_id": UUID, "outcome": "requested"}`:
recorded, never stopped. A repeated POST replays the first request and returns 200
even after the run became terminal. Refusals: unknown operation 404; `kind`
(not a candidate operation), `terminal` (already finished; nothing stopped),
`starting` (no process identity yet; retry shortly) and `not_running` (process
gone; nothing to stop) 409 with route-local fixed messages in
`OPERATION_CANCEL_REFUSALS`; `integrity` and others 409 with the generic message.
Native detail and paths are never echoed.

`StatusView.cancel_requested` and `StatusView.cancellable` mirror the snapshot
fields and are omitted when false, so existing status bytes are unchanged unless a
new cancel is possible (then `cancellable: true` is added).
`cancellable` is the single authority for offering Stop run; the page keeps no
kind or state list of its own.

Browser: `operation-stop.js` owns `window.operationStop.mount(prefix)`, which
binds `#<prefix>-group`, `#<prefix>-button` and `#<prefix>-status` and returns
`render(status | null)`. It is mounted twice and draws only from statuses the page
already reads (no extra polling): Monitor (`operation-stop`, every monitor
poll) and the Run page retained candidate intent (`capture-stop`, on Check status
or launch). **Stop run** is shown only while the latest status has `cancellable`
true and no acknowledgement is held. A click opens `window.confirm` stating that the
run ends immediately, cannot be undone or resumed, produces no candidate result,
keeps files written so far in the run folder, and that a model call in progress
may still be billed without appearing in the token report; declining sends nothing. Accepting disables the button for the pending request, so
one click sequence issues one POST. Status text: "Sending Stop…", then "Stopping
the run…" until a receipt; native `cancelled` reads "Run stopped. Files written so
far stay in the run folder; no candidate result is produced."; a receipt with another status after a request reads "Stop was
requested, but the run finished first."; a refusal reads "Stop was not recorded:
<message>" (a network failure adds that retrying is safe). While the session is
disconnected or the page's latest poll failed (`observation(true)` from `app.js`),
the line is prefixed "Last observed:"; the next successful render clears it. State
resets when another operation is selected. While `cancel_requested` is true the loop **Stop at next
boundary** and **Pause at next boundary** controls are hidden, and a `cancelled`
loop receipt reads "Research loop stopped by you before it finished. Files written
so far stay in the run folder; this run cannot be resumed." Witnesses:
`tests/unit/tools/candidate_console/test_operation_cancel.py` and
`tests/browser/operation_stop.mjs` (stubbed API).

## Recorded candidate examples

`ConsoleConfig.recorded_examples` defaults to empty. The authenticated
`GET /api/recorded-examples` lists only configured entries; the detail GET takes
an allowlist ID, never a browser-supplied filesystem path. Monitor presents
the captured three-stage proposal/implementation/validation result, labelled with
the editor's paper capability names, and reads
reported provider usage through the existing candidate-token owner and shared
token presenter. The panel labels this **candidate validation only**. It is not
a `StatusView`, operation, training result, scientific score or billing record,
and it offers no prepare, launch, retry, review or import action. A missing
captured source snapshot is reported as unavailable; source export and editing
remain separate work. The browser witness checks GET-only requests, forbids
credential and submission calls, and verifies the configured record files remain
unchanged.

## Operation list

`GET /api/operations` lists operations admitted by this console's own operation
store, most recently admitted first, at most `limit` rows (optional `project_id`
setup filter, applied before `limit`: see [Experiment setups](console-contract.md#experiment-setups)). The owner is
`tools.candidate_operations.list_operations`: it enumerates only
`{state_root}/operations/<UUID>` entries, verifies each through the same
`load_record` path as a single read, sorts by the record's `admitted_at`, and
projects at most `limit` rows through `read_operation`. It creates nothing,
claims nothing, and never launches. A non-canonical entry name or a record that
fails verification (unreadable, invalid JSON, identity or configuration
mismatch) is skipped and counted in `unreadable`, never guessed into a row. At
most 4096 directory entries are examined per request; a larger store reports
`incomplete=true`, and other operations remain readable by UUID.

`OperationListView.operations[]` carries `operation_id`, `kind`, `run_name`,
`project_id` (the reviewed editor project, when recorded), `admitted_at`,
`state`, `native_status` and, for authored loops, the same `LoopStatusView` as
status. Receipts, digests, workspace/log/output paths and credentials are not
part of the projection.

Monitor: `operations-list.js` renders the list as links to
`#monitor/<UUID>`, so selecting a row uses the existing route and Status and
logs owner. It loads once per connection (session revision) when any Monitor
route is shown while connected, including `#monitor/<UUID>`, again whenever the
bare `#monitor` route is entered, on **Refresh list**, and every 10 s while Monitor is
visible, the tab is shown and a listed operation is neither `completed` nor
`operation_failed` (M-4). Each row reads `<project> · <run name> · <local admitted
time>` (ISO and UUID on hover) and states its outcome with the shared
`operationOutcome.sentence`. With advanced tools on, unverified records get a next
step (`python -m tools.candidate_operations status --store-config … --operation-id …`).
Manual UUID entry remains available.

Receipt outcome evidence (`outcomes.py`, issues #1198/#1242): both `StatusView`
and `OperationListItemView` carry the same optional `OutcomeEvidence` projection.
`validation_passed` carries the same receipt flag to both callers, so successful
completion headlines also agree. `failed_phases` carries typed `GraphCapability`
IDs only for graph nodes/adaptors whose state is `failed`, in verified order with
repeated IDs removed. `operationOutcome.sentence` resolves these through
`editorCapabilityPresentation.label`; the list and Monitor share that renderer.
`editor-capability-presentation.js` is loaded before it and owns the adaptor label
as well as the catalog capability labels; the census covers every `GraphCapability`.
Blocked/skipped/rejected nodes are not failures. Loop aggregate receipts have no graph trace, so the projection resolves
the root through `loop_root_operation` and reads iteration receipts through
`graph_results.verified_bodies` and the worker's `verify_loop`. Missing or changed
loop evidence refuses through the existing integrity boundary on direct status reads.
The list catches only an outcome `OperationFailure` with code `integrity`, sets
that row's outcome to null and retains other rows; other failures propagate.
Successful list projections are cached in the service by `(operation_id,
receipt_digest)` only for completed snapshots with a digest. The lock-protected
LRU holds at most 200 identities; integrity refusals are never cached. Every poll
still uses the operations owner's verified listing before cache lookup; status
bypasses the cache. The cache adds no persisted identity or execution behavior.
Phases are never guessed from a false validation flag or logs. Without recorded failed nodes the
headline retains a generic failure. Native failure/timeout/interruption takes
precedence over validation flags in `operationOutcome.sentence` for every caller.

`OutcomeEvidence.completed_iterations` is the count of verified iteration receipts
with status `completed`, including preceding segments, or null without a loop trace.
The native `LoopTrace.attempted_iterations` remains unchanged: it includes a failed
attempt. Monitor and the operation list display the completed count, never substitute
attempts for completions, and show unavailable/bound-only wording without evidence.
A failure in proposal on attempt 2 after one completed iteration therefore reads
"Failed during Propose model." and "after 1 of 3 completed iterations."
This read-only projection changes no worker records, prompt bytes or identities.
`candidate_worker/test_console_list_cost.py` is an opt-in offline benchmark
(`SIDERIUS_CONSOLE_OUTCOME_BENCHMARK=1`): 20 distinct operation records, each with
three completed iterations, then three list reads. Provider/training effects use
the existing doubles; operation admission, worker receipts and list verification
are real. Timings are reported, not asserted as a machine-independent threshold.
The ordinary outcome tests cover identity-keyed reuse, refusal non-caching and
strict status reads after a cache hit.
Targeted witnesses: `test_outcomes.py`, `test_graph_results.py`,
`tests/browser/monitor_outcomes.mjs`, `tests/browser/graph_results_monitor.mjs`.

Status and logs (`app.js`): the status line is one `operationOutcome.sentence`
(M-2; native `failed`, `timed_out` and `interrupted` read "Failed: the <run, preparation,
native chain, …> …" in plain words for every kind, including a preparation (#1145),
native `cancelled` (Stop run, #1027) reads "Stopped on request before finishing; no
candidate result was produced.", and a store `unknown` state whose process reason is
`missing_identity` reads "… is starting."). A preparation with `preparation_error`
shows that fixed category as its cause; see [preparation diagnostics](console-contract.md#preparation-refusal-and-parent-failure-diagnostics).
Otherwise, for a failed operation `#monitor-cause` shows "Cause (from the
log): <last exception line>" (`operationOutcome.cause`, the last line shaped like
`Name(Error|Exception|Failure|Refusal): …`; a line over 300 characters is cut at the
last space before character 300, trailing punctuation dropped, and ends with "…", never
mid-word) from the log text already displayed; the
Run page reads the last 64 KiB of the native, then operation, log once
(`operationOutcome.readCause`) and appends the same line, for a failed launch in step 2
and for a failed preparation in step 1 (#1145; a preparation's native log is the run's
`inputs/preparation/worker.log`, which the step-1 status line also names). Loop iteration counts are singular/plural correct; `state`, `native_status`, process, reason and validation stay in the developer
Operation facts. `#operation-observed` shows local time (ISO and UUID in its title).
The status response immediately updates the observation line. A terminal state
(`completed`/`operation_failed`, process `exited`, not `finishing`) labels it
`Final status · observed …` (M-5), subject to the paused `Current status` display
described above. The log is awaited afterward. Polling (status, log, tokens) stops
only after a terminal observation in the same monitor epoch and a log response
with `chunk.missing` or `cursor >= chunk.observed_size`. A 404 `unknown_operation`
reads "This console has no operation with this ID…" and also stops polling (M-3). Re-entering
Monitor or an explicit **Read operation** reads it again. Network failures keep the
"stale" wording. Displayed log text has ANSI CSI sequences removed (M-6; the source log
is unchanged) and `#log-notice` states that logs are shown as written and not redacted
(SEC-1).

### Monitoring detached reusable preparation

Known operation status accepts `kind="prepare_reusable"` from the shared operation
owner. The console projects the reusable receipt's native `preparation_id`, not its
envelope `run_id`; candidate validation remains null. Logs and preparation token
not-applicable state use existing operation accessors. The legacy preparation
review action remains restricted to `kind="prepare"`. Code/CLI users select a
successful reusable envelope through the existing configured prepared-capture
flow. The [New run adapter](run-page-contract.md#new-run-from-saved-reusable-source) consumes this monitor without adding job persistence.

### Native browser state and evidence

`native-chain.js` owns one page-memory pending selection and reviewed request
digest; choice generation and session revision fence late responses. Changing
choices invalidates review without erasing unresolved intent. Initial launch
allocates one UUID before POST. Lost responses and reconnect read that UUID;
only explicit Retry resubmits the retained payload. There is no automatic POST or
replacement UUID. Only a confirmed admission enables explicit Review another
native capture to clear the form; this does not stop the existing operation. Reload follows the UUID URL/remembered ID for monitoring only.
No credential or launch payload enters persistent browser storage.

`native-chain-monitor.js` renders the public observation using safe text DOM.
Current evidence and terminal-time evidence are labeled separately. Missing
terminal/checkpoints are unavailable, not zero/success. Mixed/no_records, timeout,
unknown cleanup and invalid evidence retain their own fields. The existing app
poll/cursor/epoch remains the only monitor loop. All supported operation kinds
use the same token table; selecting another UUID clears prior rows/times/provenance,
and epoch checks fence late responses. Native cumulative scope appears in the
status line; identity provenance and scientific/billing limitations are in the
expandable detail. Direct UUID navigation/reconnect needs no choice
or editor fetch; the existing New run task loader is deferred to Workflow or Run entry. Empty candidate choices disable Prepare with explanatory copy.

`tests/browser/native_chain.mjs` uses the explicit Python/Playwright/Chromium and
CONSOLE_EVIDENCE_DIR variables. From a clean committed checkout it creates an
external synthetic task/capture, runs real Chromium/authenticated HTTP/detached
native shell with two pseudo iterations and checks restoration/verified outputs.
It loses an actual launch response, retains/retries one UUID, preserves unrelated
editor drafts, reloads the direct monitor and recovers through code/HTTP after
source/capture removal and monitor-only restart. Separate synthetic projection
cases exercise async fences and mixed/timeout/unknown/invalid evidence. API cost
and scientific GPU execution are zero; hardware observation is read-only. These
checks do not qualify real LLM behavior or scientific training.
