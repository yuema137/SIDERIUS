# Run preparation and launch contract

This contract owns saved-source preparation, retained-capture review and launch,
and the advanced configured-native-chain launch entry on Home. It does not own
native admission, scientific execution or monitoring semantics. The console's
[configuration](console-contract.md#configuration),
[Python policy and request binding](console-contract.md#python-policy-and-request-binding),
[HTTP boundary](console-contract.md#http-boundary),
[session and routing](console-contract.md#persistent-views-routing-and-session)
and [operations-store provenance](console-contract.md#page-local-intent-operations-store-provenance)
remain shared owners. The [Editor contract](editor-contract.md) owns source edits
and Save; [Settings](settings-page-contract.md) owns shared defaults.
[Detached preparation monitoring](console-contract.md#monitoring-detached-reusable-preparation)
and [native browser state and evidence](console-contract.md#native-browser-state-and-evidence)
retain their separate observation rules. Review and preparation are not provider
authentication, admission reservations or scientific-success qualification.

## Saved declaration candidate runs

`runnable_editor_projects` defaults to empty and may name only configured
`editor_projects`. `EditedCandidate` in `edited_candidate.py` is the shared
Python adapter for POST `/api/editor/{project_id}/candidate-review` and
`candidate-launch`. Selection contains only prepared operation UUID and expected
saved-source SHA-256; launch adds expected review digest and caller-owned candidate
operation UUID. Saving source never launches work.

The adapter resolves the same verified prepared policy as `CandidateConsole`.
Task manifest, data root, workspace and prepared LLM config observation must match
that context. Actual saved node IDs, explicit input locations and routes come from
source. Selected inputs require the existing native read-only/runtime roots.
Review observes bindings and then name-only credential readiness, without native execution. Native payload
and scientific validation remain launch-time work.

A canonical internal envelope binds full candidate request, captured source and
project/preparation provenance. HTTP returns the digest and curated effects,
excluding raw bridge arguments and source payload. Launch reconstructs bindings and
compares the review digest before loading credentials. Readiness is outside that digest. An existing candidate UUID is looked up first and
must match its admitted source/context/review identities; replay retains the
original capture even after the authoring file or workspace changes. Corrupt
existing admissions fail closed. Clients must retain the same UUID on ambiguous
responses and may inspect it through the existing monitor.

## Reusable capture consumption

`TaskChoice.reusable_runs_root: str | None = None` opts a task into discovery.
The configured existing canonical parent must lie within both explicitly supplied
operation-store preparation and candidate roots, and remain separate from state
and editor recovery. No roots are added automatically. The field is excluded from
legacy `preparation_request`; legacy separate destination mapping is unchanged.
`runnable_editor_projects` remains the project execution opt-in.

`ReusableCandidate(console)` is the shared Python and HTTP adapter. Models live in
`reusable_models.py`; `reusable_policy.py` owns console admission comparisons.
GET `/api/editor/{project_id}/reusable-captures?task_id=...&cursor=...&limit=25`
enumerates direct canonical UUID names in lexical order, not creation order. Limit
is 1–100; memory and metadata reads are page bounded. Directory enumeration is a
single direct scan without a recursive index/watcher. Unavailable/malformed entries
remain descriptors and cannot suppress other entries. Availability means metadata
can be inspected under policy, not complete preparation or native acceptance.

POST suffixes `/select`, `/review`, `/launch` use `ReusableCaptureChoice`,
`ReusableCaptureSelection`, `ReusableCaptureLaunch` respectively. Select receives
only task ID and run UUID; the server derives the path. A retained selection must
match that exact derived path before reads. Preparation-owned binding inspection
checks bounded receipt/binding/control metadata before console compares project,
original source path, task manifest, data root, original LLM config, read-only
paths, both timeouts, network, devices, environment names and every control source
path. Current authored source bytes are never re-read for capture selection.
Configured output restriction None is unconstrained; otherwise exact tuple equality
is required, including order. Captured advice/run name remain captured inputs.

Complete preparation verification and B2 builder remain mandatory after policy.
Review exposes curated paths, graph/routes, advice/resources, source/composition
identity and name-only credential readiness. `operation_request_digest` publicly
aliases the existing operation digest; no new serialization or UUID-dependent
identity is introduced. Fresh launch rechecks policy and retained capture, compares
digest, then reads credentials and calls `submit_operation`. B2 admission/dispatch
rechecks remain unchanged. Credentials are excluded from review identity.

Launch looks up the candidate UUID before any project/task/capture/credential
admission work. Existing kind, retained preparation selection and owner digest
must match; recovery submits the durable record with an empty environment. It
claims only admitted operation identity/status, not current project/source labels.
Store-config equality and static containment remain enforced by the operation
owner. Corrupt/conflicting lookup is not absence. Required configuration files
are still validated at server startup; file-independent recovery is a live-service
property, not permission to restart with missing required resources.

`ReusableAdmissionNotAttempted` is raised only before entering `submit_operation`.
HTTP adds `error.admission_not_attempted: true` for that exception. This certifies
that dispatch did not call admission; it is not global proof a UUID can never be
claimed by another caller. UI dismissal is offered only on the initial live POST
receiving this signal. Restored, retried, conflicted or ambiguous requests never
become dismissible through it. No operation-owner semantics or registry changes.

`reusable-run.js` retains one exact launch intent in localStorage before POST and
checks readback. Failure prevents POST. Pending intent is keyed by store and project
(below), so switching task/selection cannot overwrite it. While the Run view is
visible and connected, both Run controllers read their retained operation every 2 s
(paused while the tab is hidden) and once on load, reconnect and Run entry; polling
stops on release, on an initial refusal and on `unknown_operation` (Retry restarts
it). `reusable-run.js` also reads the retained preparation's status on load/connect so
Launch eligibility never waits for a manual check (R-2); a disabled Launch shows its
first reason inline in `#capture-launch-reason`. Retry is the only re-dispatch and is
offered only for an unresolved or unknown outcome; reconnect never submits.
Completed or eligible initial refused intent requires explicit dismissal and storage
readback confirmation. Operation sentences come from `operation-outcome.js`
(`operationOutcome.sentence`), shared with Monitor. Monitor uses existing
Slow-control status/log/token routes and native accepted/rejected states.

Editor projects/source state are exposed through a read-only projection/event:
project ID, enabled flag, saved digest, source availability, dirty draft and conflict
facts. Draft changes update comparison only; project/task/capture changes fence
reviews by generation. Session revision fences prior-connection replies. Disconnect
clears review content and disables network actions while preserving editor drafts
and pending operation identity. No Bearer token enters the projection/storage.

Captured training review uses `capture_facts.TrainingReview`: native values and
defaults come from the captured `native-training.settings` bytes, rechecked against
their file SHA-256 before parsing. The optional response-only
`healthgate_mode_label` is derived by
`workflow_authoring.training.policy_choice_label` from `POLICY_CHOICES`, the same
presentation owner as the authoring inspector. It is omitted for absent/unknown
values; `reusable-run.js` displays `Not declared` when no label is supplied,
including older response payloads. Native mode validation remains unchanged;
an unknown native launch mode is invalid, not a new accepted policy. The derived
label is not a launch setting, capture input, request digest or retained-intent
field. Captured files and their recorded hashes are not rewritten when wording
changes; current editor settings and task plugin loading do not supply these facts.

The three contract identifiers selected by `capture_facts` are deliberate bounded
consumer dispatch: `proposal.input` and `optional.task-composition-ref` carry task
parameter rules, and `native-training.settings` carries native training facts.
`workflows.definition.catalog.CONTRACTS` owns the full accepted contract domain;
this display projection does not redefine it. Other catalog-valid inputs (such as
storage) are skipped here, rather than parsed or required as fact sources. Selected
inputs still refuse missing observations, changed captured bytes, and conflicting
repeated facts. This is not permission for admission to skip its own capture checks.

`tests/browser/captured_health_labels.mjs` qualifies real prepared captures for
both Health modes and absent mode through authenticated HTTP and Chromium review.
A test-only mutation of the Python presentation owner reaches the displayed label;
missing-label/unknown-mode response controls exercise fallback without admitting
an invalid native request. It performs no candidate launch or training.

Qualification: focused console reusable policy/order/HTTP/recovery tests and
`tests/browser/reusable_candidate.mjs` using the same explicit Python/Playwright/
Chromium environment as the editor gate plus optional `CONSOLE_EVIDENCE_DIR`.
The real offline browser witness uses real preparation/HTTP/detached/native sandbox
CPU validation and a local deterministic provider with fail-closed URL/proxy guards.
It is not paid-provider, training, scientific-quality or production qualification.

## New run from saved reusable source

`ReusablePreparation(console)` in `reusable_preparation.py` exposes
`review(project_id, NewRunSelection)` and `prepare(project_id, NewRunIntent)`.
POST `/api/editor/{project_id}/reusable-preparations/review` returns `NewRunReview`;
POST `/prepare` returns existing `OperationHandle` with HTTP 202. `NewRunReview.source_version_name`
(omitted when absent) is the recorded Save name of `expected_source_sha256`,
display metadata; SHA-256 remains the source version identity. The console also passes
`source_version_name` into the native preparation request and top-level receipt so
capture review retains the selected name after source/history removal. This optional
field is omitted for unnamed sources and non-console callers that do not supply it;
the exact operation request digest includes supplied metadata. `NewRunReview.credential_readiness`
is a name-only precheck read in the server process before Prepare: it checks only the
task's configured `candidate_environment_names` against `credential_file`
(`named_credential_readiness((), names, path)`); provider-derived requirements exist
only after preparation, so capture review and launch recheck them. It is outside the
expectation and never blocks Prepare. Review also refuses (409 `launch_policy`, the owner's message
forwarded verbatim) a workflow whose authored training settings omit
`healthgate_mode` or `result_authority` or declare `observe_only` + `scientific`: it
calls `execute_tools.health_checks.launch_policy.validate_declared_policy` (refusals
1-3 of `validate_formal_launch`) on the same sparse payload preparation captures
(`settings_payload`). Config-dependent refusals 4-6 still run at training admission.
Review then calls `check_trainable_launch`: when the payload resolves `is_trial`
false, it reads the task manifest's dataset profile
(`workflows.task_composition.compose_dataset_profile_from_manifest`: manifest YAML
and profile JSON only, no task imports) and refuses (409 `launch_policy`) with
`execute_tools.dataset_config.single_file_mode_refusal`'s path-free message when the
profile declares no TIDMAD topology, because every round would be `single_file` and
could not train. An unreadable profile is `stale_review`. Training admission
(`candidate_worker.training_admission.refuse_untrainable_launch`, after
`run_launch_self_test`) and tuner startup (`validate_training_mode_startup`, composed
runs only) ask the same owner again. Templates declare `is_trial: true`,
`healthgate_mode: blocking`, `result_authority: scientific`, `formal_portion: 1.0`
and `max_rounds: 2` (`templates.DECLARED_LAUNCH_POLICY`). They explicitly allow
Trial before forced Formal and use the full declared training scope; native
launch defaults remain .1 and 10. The editor projects descriptions for
`is_trial`, `max_rounds` and `formal_portion` from `WorkflowLaunchConfig` through
`training.control_help`, including the per-iteration last-round rule and the
Default reset behavior. No browser-side execution/default authority is added.
Prepare reuses the same review, so the refusal there carries
`admission_not_attempted`. The browser keeps the version name
as `source_version` beside, not inside, the retained intent payload. Both use the
same authentication/origin/body boundary and threadpool transport as capture APIs.
Selection accepts only task_id, run_name, run_id, preparation_operation_id and
expected_source_sha256. Intent adds native `ReusablePreparationExpectation`;
no browser paths/resources, source bytes or credentials are accepted.

Fresh review/prepare resolves configured project/task/root, builds the native
request, invokes preparation-owned `inspect_reusable_source`, compares the shared
`check_request_policy`, then performs full native preflight and rechecks policy.
`None` output restriction is unconstrained; explicit tuples require exact equality.
The source-only helper can inspect path metadata but reads only configured source
content. Unconfigured task references fail before manifest/config content reads.
Full preflight owns actual observations; owner request digest and ordered typed
observations form the expectation. Review creates no directories or task imports.

Prepare recovers durable UUID/expectation before mutable project/task/source policy.
Known records also require retained run UUID/name/source digest to match native
request metadata. GUI project/task labels are navigation context, not durable native
admission fields. An exact recovery submits the durable operation with empty
environment and same expectation. Unknown/corrupt/conflicting records are not absence.
Absent UUIDs repeat fresh source policy/preflight, compare the retained expectation,
then call submit; owner fresh-preclaim observation checks remain authoritative.
Only console pre-submit failures get `admission_not_attempted`; recovery or submit
failures never get that signal. Preparation never reads credentials.

`new-run.js` requires saved parsed v2 source, enabled project, digest, no draft,
conflict or save in flight. Task starts at an explicit blank placeholder. It allocates
run/preparation UUIDs once for the current form and retains them across reviews.
Editor projection adds `reusableSource` and `saving`. Generation/project/session
fences invalidate stale task/review responses. Pending intent survives form/source
changes. Successful preparation is not automatic candidate dispatch.

New preparation task eligibility uses the controller's accepted `/api/choices`
response for the current session, independently of the public `newRunGate.ready`
editor/source readiness signal. Session changes immediately invalidate accepted
choices; loading/errors cannot interpret cached `consoleTask.tasks` as current root
configuration. A task-bound setup locks the task ID even when its metadata is absent.
If its current choice has no `reusable_runs_root`, the task fact remains visible,
any other-task selection is cleared, and both Check inputs and Prepare (including
their event handlers) are blocked with task-specific Workflow runs folder guidance.
A successful absent/empty choice list is authoritative; pending or superseded reads
are not. Reconnect after configuration/restart reloads eligible task choices.
Existing retained preparation task/request bytes remain authoritative for display,
observation, Retry and Forget; Start over reapplies the current setup's lock.
The backend's configured task/root admission remains unchanged. The Node-only
`tests/browser/new_run_task_eligibility.mjs` witness executes the shipped controller
with deferred session choices/reviews and actual setup/editor/session events.

`reusable-intents.js` coordinates only the candidate and preparation records, keyed
by the opaque operations store id from `/api/choices` and the editor project:
`siderius.reusable-{candidate,preparation}.v2/<operations_store_id>/<project>`
(payload unchanged: version/origin/project/exact intent). A record of another store or
project is never read, checked or blocking here (`eligible()` covers only the current
pair). A legacy per-origin `…v1` record whose `project` equals the current project is
moved once under the current store's key on first context; it is then checked
against this store like any other record. Without a known store id and project no
record is read and Prepare/Launch stay disabled.
Before dispatch/retry/state update/dismissal, stored serialization must equal the
retained record. Readback failure prevents POST. Release evidence is in memory,
requires matching kind/UUID/request digest, and is cleared by storage events.
Completed/operation_failed plus exited process, or confirmed spawn_failed, permits
release; finishing/unknown/alive does not. Only initial live pre-submit refusal
permits refused-intent dismissal. Restored/retried/404 `not_found`/transport
outcomes retain identity. **Forget** (R-3): `dispatching(kind, record)` is recorded
before every POST of the record in this page; a later status read answering typed
`unknown_operation` (`observeUnknown`) starts a confirmation: the page keeps polling,
and the record becomes forgettable only when a second typed-unknown read arrives at
least 5 s after the first (L-5: a single read can precede an admission whose response
the network lost). Forget is therefore offered only after this page's own Retry (or
first dispatch) was followed by two such reads. Forget asks for confirmation, is never offered while the operation is
known and unreleased, and only removes the browser record. Explicit removal rereads identity and confirms absence. This is advisory
coordination, not atomic localStorage locking; the native store serializes effects.

An inspected released preparation history may coexist with candidate launch.
Explicit Open requires completed prepare_reusable with verified receipt and native
prepared status; it calls B3's public `openPrepared` selection action, which fences
older lists/selections/reviews and invokes server `/select`. Candidate Review and
Launch stay explicit. A retained context for another editor project asks the user
to select that project first. A standalone Slow-control UUID never guesses task.

Qualification: `tests/unit/tools/candidate_console/test_new_run.py` owns fresh
policy-before-read, isolated source/manifest/config drift, exact recovery metadata,
HTTP parity and refusal ordering. `tests/browser/new_run.mjs` uses the existing
explicit browser environment and real offline preparation/native candidate worker
with guarded local deterministic provider. It does not qualify real model quality,
training, API access or GPU execution.

## Source-declared native training

The same saved-source New run / retained-capture controllers accept reusable
four-stage declarations. Settings are edited in the tuning inspector or source,
then reviewed and saved; neither NewRunSelection nor launch payloads add setting
overrides (their only addition is the optional `run_seed`, [Run seed](#run-seed-issue-983)).
The source hash binds sparse authored presence. Preparation resolves settings and
seed through native owners; launch invokes the existing native tuner. Old three-stage
source is never automatically upgraded. The inspector labels epoch ceilings
and has no seed control (per-purpose seed pins are retired), exposes omission/null/value, preserves advanced
rules and disables numeric/checkbox/default/null controls while source is dirty.
Invalid numeric drafts survive node navigation and block Review/Save until repaired
or explicitly replaced by default/null. Read-only rule summaries disclose task
constraints are still runtime-owned. Set `CONSOLE_TRAINING=1` for the four-stage
mode of the existing `tests/browser/new_run.mjs` command.

Offline browser and code witnesses exercise detached operations, native admission,
protocol/staging and terminal output verification with provider, measurement and
tuner effects substituted. They establish transport and artifact integrity, not
real scientific training, historical replay, API access or GPU qualification.

## Run seed (issue #983)

The console shows and accepts only the 53-bit `run_seed`
([seeding](../../../docs/agent-reference/mechanisms/seeding.md)); derived 63-bit
seeds stay in record files. `seed_labels.py` owns every seed sentence.

- **Input.** Step 2 of the Run lane (Prepared run, `reusable-run.js`) has an
  optional **Seed** field under **Optional settings** (`#capture-optional`);
  `seed-input.js` accepts blank or a whole number in `[0, 2**53 - 1]` before
  sending, and Pydantic (`RunSeed`) validates again. It is sent as
  `ReusableCaptureSelection.run_seed`, and review/launch build the candidate
  with `build_reusable_operation(..., run_seed)`, so the reviewed
  `request_digest` binds the seed and a changed seed requires a new review.
  Step 1 (Prepare) has no Seed field: a preparation generates and records its
  own seed. The API still accepts `NewRunSelection.run_seed` (it becomes
  `ReusableCandidatePreparationRequest.run_seed`; a retained intent whose seed
  differs from the admitted request is refused like any other changed run
  metadata). Blank omits the key: selection bytes and request digests are the
  pre-seed ones.
  Configured native chains take the seed only from the capture declaration
  (`run.run_seed`); the browser cannot add one.
- **Review.** `NewRunReview.seed`, `ReusableCaptureReview.seed` and
  `NativeChainReviewView.seed` carry `review_label`: `Seed: N (you set)` or
  `Seed: generated at launch`.
- **Readback.** `StatusView.run_seed` is the operation record's
  `RunSeedBinding` (omitted when absent); `StatusView.seed` and
  `OperationListItemView.seed` carry `readback_label`: `Seed: N (you set)`,
  `Seed: N (generated)` or `Seed: unrecorded (pre-seed run)`. Native chains use
  the lock readback checked against the declaration
  (`NativeChainObservation.run_seed`): before the lock exists the line says it is
  not recorded yet, and `run_seed_anomaly` shows `Seed: not shown (the run lock
  contradicts the reviewed declaration)`, never the value. Status shows the line
  in its facts list; the operation list appends it to each row.

## Configured native chains

`ConsoleConfig.tasks` and `native_chain_choices` default to empty tuples. An empty
configuration supports known-UUID monitoring; a native-only configuration requires
no candidate task or editor. `NativeChainChoice(choice_id, label, request)` uses a
unique task-style ID, a 1–160 character label and the public
`NativeChainOperationRequest` unchanged. Startup checks canonical configured paths,
not capture freshness, pinned contents or destination availability. An explicitly
configured credential file is still validated at startup; after deletion, restart
with `credential_file: null` for monitoring or repair that file.

`NativeChainConsole(console)` provides `choices()`, `review(selection)` and
`launch(selection)`. HTTP GET `/api/native-chain/choices` returns descriptors only.
POST `/api/native-chain/review` accepts `NativeChainChoiceSelection(choice_id)`.
POST `/api/native-chain/launch` accepts `NativeChainLaunchSelection(choice_id,
operation_id, expected_request_digest)` and returns `OperationHandle` with202.
The shared RequestBoundary and threadpool transport apply unchanged.

Review returns choice ID/label, public request digest and `NativeChainAdmission`,
plus request fields capture_path, envelope, read_only, network, devices,
environment_names, timeout_seconds, input_max_bytes, max_iterations_observed and
max_observation_bytes. `credential_readiness` observes required names from admission
and forwarded names from the request through the private-file reader; it neither
reserves admission nor authenticates providers. Admission supplies run/recipe,
workspace/final iteration, capture/input identities and checkout/Git paths. Full
scientific settings, source bytes, checkout commit SHA and routes are not a console
review projection; inspect the original capture for those settings.

Launch first looks up the UUID, before choice/capture/source/credential reads.
An existing native-chain record must match the public request digest; it is
submitted unchanged with empty launch environment. Choice ID/label need not still
exist or match. Corrupt/conflicting records refuse, never become fresh launches.
For absent UUIDs, resolve configured choice, compare digest, call the public native
review owner, check editor separation, read selected credentials and submit the
identical typed request. Operation admission owns concurrent claims and rechecks.
No console runtime, claim, request registry or automatic retry is introduced.

Fresh review/launch refuses pinned input or capture paths writable by configured
authoring projects: source_file, sibling .<source-name>.authoring.lock,
<source-name>.versions.json and recovery
descendants. Writable destination/recovery overlap also refuses. Unrelated sources
in the same project remain editable. Existing-record recovery bypasses this fresh
policy. External edits remain subject to native capture rechecks before dispatch.

`StatusView.kind` includes native_chain and its optional `native_chain` field
projects the public `NativeChainObservation` unchanged. Absent native_chain is
omitted for legacy responses. Receipt-derived fields remain null and
receipt_available false for chains. Current evidence and terminal-time evidence
remain distinct; lifecycle completion is not scientific success. Token reads
use the shared operation accessor and return one whole-chain cumulative snapshot,
including continuations. They validate controls and available identity anchors
without revalidating scientific output payloads; native-only scope/identity metadata
discloses that boundary. Status/log reads
never require configured choices, candidate tasks or editor selection.

### Run workflow version selection

Step 1's `new-run-version` select consumes `editorVersions.listing`, populated by
GET `/api/editor/{project_id}/versions`, the same authoring owner as editor history.
The default is Latest saved (current file name, or current file when unnamed).
Named saved rows follow in reverse record order with name, local saved time and
12-character SHA-256 prefix. Selecting a row sends `NewRunSelection.saved_version_name=<name>`
and its SHA; the default omits the name and retains current-file drift checks.
Changing selection invalidates review. Historical review waits while its version list
is loading or unavailable, preserving the chosen name. A retained intent locks the selector;
Prepare the current version starts over and resets it to Latest saved.

For an explicit saved row, the console requires a matching name and SHA in an `origin="saved"` record
and validates `read_recovery_copy` before constructing the native request with
`source_path=<configured recovery_directory>/<sha256>.py`. Missing, unsafe or
hash-mismatched copies and missing/invalid records refuse HTTP 409
`saved_version_unavailable` before admission. Native preparation rechecks the hash
at capture and verifies origin during publication, so subsequent drift also refuses.
The source file is never rewritten. Relative task locations still resolve against
configured `project_root`; `workflow.py.snapshot` contains the selected exact bytes.

Capture policy accepts only the configured source path or that setup's exact
SHA-addressed recovery path, with the existing project/task checks. Capture review
uses the receipt name, falling back to the configured source's version record for
older receipts. It does not require a recovery copy after preparation. Run's older
version notice names the captured and latest versions (SHA prefix when unnamed).
Non-console routes retain their existing source selection behavior.

Regression evidence: `tests/unit/tools/candidate_console/test_new_run.py` covers
historical review, native preparation snapshot/receipt, current-file preservation,
review after source/recovery removal, and missing/corrupt/unrecorded recovery refusals.

`tests/browser/named_versions.mjs` witnesses shared-list ordering, historical selection
preservation across Save and delayed history loading, and the Prepare current reset.
