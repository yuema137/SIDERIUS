# DataAnalysisAgent

> Selects and executes authorized scientific-analysis skills under a bounded resource envelope, then returns a structured `DataAnalysisReport`.


## Structured evaluation prompt context

Structured-output calls and repairs receive the shared block. Units and meanings inform analysis without granting scoring or feasibility authority.

The run-scoped composition supplies this context through the shared append path.
Absence adds no bytes and never enters the new boundary under historical profiles.
The [evaluation contract](../../execute_tools/evaluation-contract.md#evaluation-prompt-rendering)
owns formatting, profile admission and runtime capability distinctions.

## Position in the pipeline

- **CLI entry**: **absent** — standalone callers use the Python capability API because task-owned materialization is an executable protocol object, not an arbitrary filesystem convention.
- **Upstream**: any caller that can construct `DataAnalysisInput`; workflow-owned edges may combine an Interpretation-produced `AnalysisBrief` with optional Literature Review evidence. The node has no knowledge of workflow order.
- **Downstream**: humans and external orchestrators may consume `DataAnalysisReport` directly; the reference Proposer path uses `local_typed_evidence`.
- **Protocol**: `local_analysis_input` constructs the capability input; `local_typed_evidence` owns the bounded Proposer projection.

## Input

**Schema**: `DataAnalysisInput` in `agent/schemas/data_analysis/context.py`

| Field | Type | Required | Default | Description |
|---|---|:---:|---|---|
| `schema_version` | `Literal[1]` | No | `1` | Public contract version. |
| `request_id` | non-empty string | Yes | — | Stable analysis-attempt identity. |
| `task_context` | `AnalysisTaskContext` | Yes | — | Caller-independent scientific task meaning. |
| `analysis_brief` | `AnalysisBrief` | Yes | — | Questions describing what to investigate, not how to execute. |
| `available_assets` | tuple of `AnalysisAsset` | Yes | — | Safe descriptors and identities only; never bulk content. |
| `declared_scope` | `DeclaredAnalysisScope` | Yes | — | Task/caller-declared raw-input assets and ordered certified prior models; a ceiling, not an access grant. |
| `prior_evidence` | tuple of `PriorEvidenceRef` | No | `()` | Explicitly referenced prior evidence. |
| `literature_evidence` | `DataAnalysisLiteratureEvidence` or `None` | No | `None` | Source-backed hypotheses/caveats supplied by a typed workflow edge. Reasoning context only; it grants no asset, information, skill or preprocessing authority. |
| `access_policy` | `AnalysisAccessPolicy` | Yes | — | Split-, information-, and field-level anti-leakage authority. |
| `resource_envelope` | `AnalysisResourceEnvelope` | Yes | — | Overall deadline, per-skill timeout, device, memory, and sampling policy. |
| `allowed_skill_packs` | tuple of `SkillPackRef` | Yes | — | Caller-approved, content-pinned packs available for discovery. |
| `generated_skill_registry` | `GeneratedExperimentSkillRegistryRef` or `None` | No | `None` | Exact run-scoped generated-skill snapshot explicitly supplied by the caller. |
| `allow_generated_skill_promotion` | boolean | No | `False` | Allows one bounded reuse decision after successful generated-program execution; grants no data authority. |
| `human_advice` | string or `None` | No | `None` | Auditable priorities or scope guidance; grants no data access. |
| `source_scope` | `AnalysisSourceScope` or `None` | No | `None` | One resolved run-wide raw-input/model scope. `None` allows automatic choice only within `declared_scope`; a lock narrows that ceiling. |
| `retain_model_outputs` | boolean | No | `False` | Output lifetime only. Historical predictions generated for an action are retired after its consumer unless explicitly retained; this does not change source authorization. The value participates in the input/plan identity. |
| `storage` | `StorageConfig` | Yes | — | Capability-owned persistence destination. |
| `caller` | `CallerIdentity` | Yes | — | Identity of the workflow, human, orchestrator, or capability making the request. |

## Output

**Schema**: `DataAnalysisReport` in `agent/schemas/data_analysis/report.py`

| Field | Type | Description |
|---|---|---|
| `schema_version` | `Literal[1]` | Public report-contract version. |
| `report_id` | string | Stable report identity. |
| `analysis_attempt_id` | string | Request/attempt that produced the report. |
| `input_digest` | SHA-256 | Canonical input identity. |
| `plan_ref` | `CertifiedArtifactRef` | Persisted validated plan identity. |
| `analysis_scope` | tuple of scope descriptors | Exact requested scopes represented by executed invocations. |
| `executive_summary` | string | Bounded synthesis of the measured evidence. |
| `question_outcomes` | tuple of `QuestionOutcome` | Disposition of every brief question. |
| `assets_inspected` | tuple of strings | Asset identities actually materialized. |
| `source_scope` | `AnalysisSourceScope` or `None` | Exact effective raw-input/model scope echoed beside actual inspected assets. |
| `findings` | tuple of `DataFinding` | Structured, cited scientific findings. |
| `skill_result_summaries` | tuple of `SkillResultSummary` | Legacy-named bounded summaries of full append-only certified analysis-execution results. |
| `skill_result_refs` | tuple of `CertifiedResultRef` | Identities of full result rows. |
| `artifacts` | tuple of `CertifiedArtifactRef` | Certified plots/tables/files produced by skills. |
| `modeling_relevance` | tuple of strings | Scientific relevance statements; never modeling decisions. |
| `limitations` | tuple of `ReportLimitation` | Explicit limitations and affected questions. |
| `unresolved_questions` | tuple of strings | Questions the executed evidence did not resolve. |
| `resource_usage` | `AnalysisResourceSummary` | Attempt count and observed runtime/memory summary. |
| `provenance` | `DataAnalysisReportProvenance` | Input, policy, plan, discovery, and result-set identities. |

## CLI usage

The standalone capability remains a Python API because materialization is an
executable protocol object, not a file path. The fixed workflow accepts an
inline `--analysis_source_prompt` string; no advice file or YAML edit is needed.
The accepted, inspectable syntax is `auto` or one lock of the form
`lock: raw=<asset IDs|all>; models=<all|none|last:N|last_rounds:N|ids:IDs>`. The raw IDs
and model IDs must already be in the caller's declaration. For example:

```text
--analysis_source_prompt "lock: raw=validation-input; models=last_rounds:2"
```

The scope never includes ground truth or a previously saved prediction dataset.
An eligible prior model may process explicitly bound raw input; the resulting
prediction is transient evidence, not another selectable source. `last:N`
selects the most recent N certified models; `last_rounds:N` selects models
trained in the previous N workflow iterations, counting an iteration with no
model as a round. The latter requires a caller-declared chronological iteration
history; the fixed workflow supplies it from its own iteration sequence.
Absent/`auto` and `models=all` retain all eligible prior models. The workflow
certifies each prior artifact against its exact tuning record, task composition,
and current chain workspace; the model's training iteration need not equal the
current analysis iteration. Unknown IDs and ambiguous directives fail closed.
AnalysisAccessPolicy independently checks
the split, operation and concrete metadata fields; neither the prompt nor
literature/advice grants access. Online material is cited reasoning context,
not implicit data or sandbox network access.
Task-certified model-compatible input views may inherit a selected raw input
only when they are already declared and provenance names that exact parent.
Planning retains policy-validated `identity` metadata for selected assets (for
example, declared units or acquisition cadence). These descriptors have no
split by contract. Derived metadata remains constrained by the selected source
scope, and no metadata from unselected assets is included. Preserving an
identity descriptor does not authorize reading targets or additional data.
Report synthesis receives task context and this same filtered asset projection,
so declared units and acquisition metadata remain available when interpreting
measurements. Descriptors are context, not measured findings. Artifact references
do not expose their contents or grant additional reads.

### CLI arguments

Fixed-workflow entry points accept `--analysis_source_prompt`. Standalone callers
may use `agent.data_analysis.source_scope.apply_source_prompt(inp, prompt)` or
construct a validated `DataAnalysisInput.source_scope` directly; both routes use
the same plan-resolution and materialization guards.
`apply_source_prompt` rebuilds through full `DataAnalysisInput` validation using
the shared lossless `model_record_value` projection. Nested arbitrary asset
metadata retains NaN, positive/negative infinity, null and strings; applying a
lock cannot collapse those scientific identities or widen the declared scope
or access policy. Corrected non-finite identities can change digest-bearing
prompts; historical reproduction retains its external framework/environment pin.

## Python API usage

```python
from nodes.data_analysis_agent import DataAnalysisAgent

# `inp` is a validated DataAnalysisInput. `task_capability` implements the
# public TaskAnalysisCapability materialization/export protocol.
report = DataAnalysisAgent(
    task_analysis_capability=task_capability,
    # Optional caller-approved capability for active inference from immutable
    # TrainedModelArtifact descriptors. The analysis agent never loads a
    # checkpoint or resolves a model plugin itself.
    historical_model_inference_capability=historical_inference_capability,
    provider="gemini",
    model_id="gemini-3.1-pro-preview",
    # Required: the run's RunSeed (the fixed workflow passes its lock's seed).
    # run() raises MissingRunSeed before any LLM call when it is None.
    run_seed=run_seed,
    # Optional caller iteration, a generated-program seed coordinate.
    analysis_iteration=iteration,
).run(inp)
```

`run_seed` is a constructor argument, not a `DataAnalysisInput` field: the
input's canonical digest (`input_digest`) is rendered into the plan prompt,
which must not vary with the run seed. See
[sampling seed](#sampling-seed-issue-983).

## Storage outputs

For local storage, the node writes beneath
`{workspace}/data_analysis/{run_name}/{request_id}/`: `input.json`,
`discovery.json`, `plan.json`, `sampling_seeds.json` (each invocation's
executed sampling seed and the run's `program_seed` for nondeterministic
generated programs, `AnalysisSamplingSeeds`; seed calls generated source
hard-codes go to `generated_analysis/seed_calls/`), append-only `skill_results.jsonl`, append-only
`inference_receipts.jsonl` and `prediction_retention_receipts.jsonl` when historical inference is requested, immutable
certified artifacts, and bounded `report.json` / `report.md`. When a capability
gap requires custom analysis, exact generated source and its validated
declaration are stored content-addressed below `generated_analysis/` before the
final executable plan is created. Materialization copies and staging
directories are removed after the bounded worker exits.
Promoted skill source/declarations and immutable registry manifests live below
`{workspace}/data_analysis/{run_name}/generated_skill_registry/`; the next
request sees them only when its typed input carries the exact registry ref
returned in the prior report's provenance. The fixed workflow restores that ref only from an
explicitly committed prior iteration in the same chain workspace, verifies its
content, and passes it through the Interpreter-to-Analysis typed adapter.
An additional promotion copies verified prior program content into the new
iteration's registry before publishing a new immutable snapshot; it never
mutates the prior registry. Standalone callers may pass the same typed ref
directly.

The low-level `promote_generated_program` helper accepts `existing=None` for
an initial promotion. Otherwise, `existing` must be an unchanged snapshot
verified by `load_generated_skill_registry` with its executable content already
in the destination `registry_root`. For a snapshot from another root, first use
`import_generated_skill_registry_snapshot(..., destination_root=registry_root)`,
which verifies and copies that content. An unchanged snapshot returned by a
preceding successful promotion in the same root may also be passed to the next
promotion. In every case, its referenced executable content must remain available
in that root. The helper verifies and copies the newly promoted program; it does
not verify arbitrary prior registry instances. Constructing a Pydantic model or
recomputing its hashes does not establish executable verification: load/import
remain the verification boundaries for externally supplied snapshots. These
caller prerequisites grant no additional trust to generated code.

### Literal values and metadata in the human report

`agent.data_analysis.rendering.render_report_markdown` owns `report.md`
presentation; `AnalysisRunStore.write_report` publishes that text separately
from canonical `report.json`. A literal string containing any Python
`splitlines()` separator, or beginning with a double quote, is displayed as an
ASCII JSON string on its existing report line. Decoding that displayed
literal with `json.loads` recovers the complete validated string. Reserving a
leading quote prevents an ordinary encoded-looking string from colliding with
the display of a multiline value. No content is truncated or removed. The single
consumer-local `_literal_text` owner is shared by string measurement values and
these twelve displayed metadata slots: report ID; raw-input/historical/inspected
asset IDs; question and finding IDs; skill and generated-program method IDs;
measurement result key and unit; coverage population unit and split ID.

Empty and other ordinary single-line strings, including Unicode and inline
Markdown, keep their existing bytes. `None` remains `suppressed`; every
non-string value retains `str(value)`, including booleans, signed zero,
subnormal and non-finite floats. Canonical report values/bytes, typed protocol
projections, scientific evidence and prior published reports are unchanged.
This is literal line-boundary containment, not general Markdown sanitization.
Descriptions, summaries, statements, confidence rationale, modeling relevance
and other intentional narrative prose retain their existing rendering. Validated
status/mode enums and numeric counts are unchanged. Non-displayed references are
not part of this presentation boundary. Metadata schema normalization (including
`NonEmptyStr` whitespace normalization), equality, references and access-policy
constraints are not changed by presentation.

Report ID acceptance by the standalone typed report consumer does not imply a
native-node identifier injection: the node derives its report ID from a request
ID that `AnalysisRunStore` first validates as a safe path component. Generated
program persistence likewise retains its ID checks. Unit metadata has a genuine
native result-to-summary path: the native report builder copies the certified
result's `quantitative_results[:32]` without rewriting units. Direct typed
consumer coverage and producer reachability must remain distinct; this change
does not claim a hostile full native campaign for every metadata slot.

The consumer-local helper depends only on stdlib JSON; the human report does
not import the proposer's private presentation helper or native-training
templates. Editing this renderer changes `rendering_assembly_digest`, whose
source set includes `agent/data_analysis/*.py`. Explicit profiles/bindings pinned
to an earlier rendering assembly retain their existing fail-closed admission;
there is no archive rewrite, identity migration or qualification bypass.
Retain historical source/profile pairs or separately qualify a new explicit
experiment profile as needed. Other source identities must be checked against
the selected revision; this formatting repair does not establish scientific
artifact reproduction.

Regression evidence: `tests/unit/agent/data_analysis/test_report_rendering.py`
checks all line-separator families, quote collisions, short/large Unicode
values, non-string/safe-string whole-report controls, and actual
`DataAnalysisAgent.run` to real store publication with canonical bytes intact.
Reverting value presentation must fail both the literal checks and real
Markdown publication witness. `test_report_metadata.py` checks every coherent
typed metadata seam, representative separator/quote/size policies, safe whole
report bytes and unchanged prose. `test_report_metadata_publication.py` checks
direct report-ID publication, native unsafe-request-ID refusal, and actual
certified-result-to-native-synthesis-to-node/store unit publication with raw
result/report bytes intact.

## Sampling seed (issue #983)

Owner: `agent.data_analysis.sampling_seed`
([seeding contract](../../../docs/agent-reference/mechanisms/seeding.md#data-analysis-sampling)).
Explicitness belongs to the operator's `AnalysisResourceEnvelope`:
`declared_sampling_seed()` is the envelope's `sampling_policy.seed` only when
the policy file set it (`"seed" in model_fields_set`). The envelope serializes
`sampling_policy.seed` only when declared, so the declaration survives the
input's dump/validate round trips and an undeclared seed is never shown.

The same envelope owns supplied resource ceilings. `wall_time_budget_s` and
`per_skill_timeout_s` must be positive finite values; the per-skill ceiling
cannot exceed the whole-node budget. Supplied `max_vram_gb` and
`max_host_memory_gb` must also be positive finite values. Their optional `None`
or omission continues to mean that no ceiling was supplied for that resource;
validation does not replace it with zero, infinity or a guessed machine cap.
The shared schema is embedded in standalone input, workflow configuration and
historical inference requests. `DataAnalysisAgent.run` validates raw input
before constructing the run store, publishing input, binding the deadline or
calling discovery/planning/execution. Workflow configuration validates before
binding its task capability. Interface resolution, parameter-validation workers
and skill execution retain the caller's optional host-memory ceiling.

Legal finite and absent values retain their JSON schema, defaults and canonical
serialization. An old non-finite envelope remains inspectable as immutable raw
record evidence, but current typed input/configuration loading refuses it; no
archive rewriting, guessed value or legacy admission bypass is provided. This
is an admission correction, not a record encoding migration. Reproduction under
historical source retains the original framework/environment pair; current
execution must satisfy current admission and the relevant source identities.

- **Declared.** `resolve_analysis_plan` refuses a planned invocation whose
  `sampling_plan.policy.seed` differs (`AnalysisPlanResolutionError` naming the
  declared seed; the existing replan allowance applies). The plan executes as
  written, and every prompt renders the seed exactly as before.
- **Derived.** After plan acceptance, `apply_sampling_seed` replaces each
  invocation's policy seed with
  `derive_seed(run_seed, "data_analysis.sampling", SeedCoordinates())` before
  authorization and materialization; the stored `plan.json` keeps the LLM's
  value. The selection and generated-program envelope dumps, the plan input and
  the Interpreter's analysis-brief envelope omit `seed`; report synthesis omits
  `coverage.sampling_seed`. The task's selection identity and the report's
  coverage carry the executed seed.
- **Record.** `sampling_seeds.json` lists `invocation_id`, `sampling_seed`,
  `sampling_seed_source` (`declared`/`derived`) and, when derived,
  `llm_plan_seed_ignored`. It is written after plan publication and is never
  prompt, skill or generated-program input.

Consequence (operator decision D-OP-3.3): an undeclared seed differs per run,
so identical policies select different rows across runs and materialized views
are not reused across runs. Resume within one run keeps its seed.

## Key behavioral notes

- Discovery reads manifests only. Selected implementations are imported in a bounded worker after interface resolution.
- Reference/configured skills are preferred when they cleanly answer a question. A real toolbox gap may instead trigger a separate source-generation stage. That stage validates and persists one immutable `GeneratedAnalysisProgram`; only then may the final `AnalysisPlan` reference its exact `GeneratedProgramIdentity`. Resume never regenerates equivalent source.
- Generated `source_code` is Python even though its enclosing declaration is JSON. Source validation rejects JSON literal names (`null`, `true`, `false`) before persistence. One existing bounded structured-output repair may change only those literal spellings to Python (`None`, `True`, `False`) while preserving the tokenized program, `match` pattern semantics, and all other executable declaration fields; repair refuses ambiguous Python bindings of those names. A changed scientific computation fails the semantic guard. The repair is receipt-visible, and only the validated final source is content-addressed and executed.
- `AnalysisPlan.invocations` is a discriminated union of trusted skill invocations, already-persisted one-off generated-program invocations, and discovered generated-experiment-skill invocations. Pre-union persisted skill wire forms remain readable.
- Before any action runs, a plan rejected by structured-output validation/repair or by binding resolution has a caller-configurable shared complete-replan allowance (one by default). The fresh attempt receives the concrete validation error and uses the same immutable discovery, program declarations, access policy and whole-node deadline. Representation-only repair still cannot change decisions; a fresh plan may correct them, then must pass all schema and resolution checks. The existing `data_analysis.plan.resolution_retry` label identifies this second attempt. With the default policy there are at most two planning attempts, each with at most one schema-only repair (four plan model calls total). Exhausted structured-output recovery before plan publication produces an explicit non-execution report: all questions unresolved, no inspected assets, no findings, and a preparation-failure limitation delivered to the consumer. This is not successful empirical analysis. Access/resolution failures still raise; provider, persistence and deadline errors are not converted into planning retries. Failures after execution, including evidence grounding, retain their existing refusal behavior.
- Generated-program drafting precedes the plan loop and has a separate caller-configurable fresh-generation allowance after structured-output repair fails (one by default: at most four generation/repair model calls, all under the original deadline). Generation repair prompts preserve generated-program seeds; historical-inference seed rules appear only in plan repair prompts. Only a validated source may be persisted or executed.
- Failed structured-output receipts retain the initial and, when available, repaired JSON drafts alongside their hashes and validation errors. These node-owned diagnostic drafts are untrusted evidence, never executable plans. Only the validated, fully resolved final plan is persisted as `plan.json` and executed.
- Generated-program and generated-experiment-skill bindings must use `materialize` for ordinary certified input views or `infer` for trusted prediction views, never `read`. A retry grants no additional data access.
- Promotion is optional and explicit. A bounded structured decision may add a completed program to an immutable run-scoped registry. The decision sees the exact verified declaration and complete source (at most 24 KiB); larger programs remain one-off rather than being promoted from a truncated preview. The review asks whether the operation is generic across unrelated datasets, not merely useful again on the present task. This is an LLM judgment, not proof of scientific correctness. The resulting local skill exposes a normal `SkillCard`, `SkillDeclaration`, and resolved parameter interface, but its exact originating program identity remains the execution authority. No directory scanning or mutable global registry is used.
- Planning keeps `RequestedInformation` strict: only `metadata` may name explicit `fields`; `data`, `target`, `prediction`, `residual`, and `identity` use no fields. Each binding must include its selected input slot's required information and may add only that slot's declared optional information or validated invocation-selected metadata. Split-level target visibility does not make target valid for a data-only slot. One bounded repair may delete an illegal non-metadata `fields` value because it carries no access authority. It may also remove a forbidden seed from deterministic historical inference; a stochastic seed, determinism posture, model, binding, format, sampling, parameters, and other plan semantics remain protected.
- A `SamplingPlan.requested_scope` may retain its existing explicit descriptor or use `{"kind":"certified_asset_scope","asset_id":"..."}`. The latter resolves only after plan binding, from an asset bound by that same invocation (including a declared inference input), and only when every bound asset has the identical certified scope. This avoids asking an LLM to reprint a large task-owned opaque scope. It is not an access grant: materialization receives the resolved exact descriptor and still runs the ordinary scope and information authorization checks. Mixed-scope invocations fail before execution.
- A skill receives only already-authorized `MaterializedAnalysisView` content and cannot resolve asset IDs or scan the workspace.
- A generated program receives the same authorized materializations through a narrow JSON/NPZ runner ABI. It proposes a bounded `SkillPayload`; the trusted parent validates measurement semantics, certifies effective coverage and artifacts, records resources, and constructs the canonical result. Source code is never itself scientific evidence.
- Generated-program instructions enumerate the descriptor fields emitted by `generated_program_executor.py`. Discovery metadata is not implicitly available to executed source. Coverage counts the declared population unit once across aligned views, including task-declared window populations; slot names do not identify source files. Missing grouping metadata must produce an explicit limitation or failure, not fabricated groups or measurements. These instructions explain existing certification and access rules without relaxing them.
- The generated-program v1 runner accepts exactly `siderius.numeric-array.v1` and `siderius.timeseries-array.v1`. Its declaration is validated against those exact IDs before persistence and final planning; the task materializer may still refuse a request, which becomes a typed failed invocation rather than changing formats or aborting the workflow.
- Execution origin selects the trust path. `reference_skill` and `configured_external_skill` use the operator-approved skill worker. `generated_program` and `generated_experiment_skill` use `AnalysisCodeSandbox`; promotion never converts code into trusted code and no ordinary-subprocess fallback exists. The result/report surfaces retain the exact origin and mutually exclusive skill or generated-program identity.
- Full results remain append-only; the canonical report contains bounded summaries and certified references. Its Markdown rendering also lists the bounded certified measurements for each attempted action, including failures, so a human can inspect the quantitative basis without opening every artifact. This display does not turn failed results into findings.
- The run-wide source scope covers authorized raw inputs and certified historical models. Per-sample historical predictions are generated on demand for a consuming action, not treated as a long-lived source inventory. Targets and stored historical outputs do not enter this scope.
- Active historical inference is an injected capability. A validated plan must identify the immutable `TrainedModelArtifact`, exact input binding, split, selection, prediction contract and evaluation configuration. The inference worker receives no target; target-dependent diagnostics use a separate authorized materialization.
- A generated one-off program or promoted experiment-local skill may bind one historical model through `operation="infer"` when its declared slot accepts certified predictions. The trusted inference capability receives the exact authorized raw input and emits a certified transient prediction view; the inference binding exposes only that view to the untrusted analysis sandbox. Generated code never receives the checkpoint, plugin, or private inference-input path. Any separate ordinary data or target input still requires its own declared slot, binding and authorization. The same inference and retention receipts are recorded for trusted and generated consumers.
- After the consuming action, the injected capability verifies and either retains or retires its exact certified prediction according to `retain_model_outputs`; failures are recorded and cannot produce a completed finding. A retirement tombstone prevents a deleted prediction from being mistaken for a resumable cache hit. See [model-output retention](../../../docs/reference/model-output-retention.md).
- In the fixed workflow, an optional caller-owned `historical_inference_base_asset_id` can make prior certified training records available as model assets. The task-owned `TaskHistoricalInferenceInputCapability` derives candidate-compatible inference input geometry from verified model/profile content within the declared base region. This workflow edge only prepares plan-visible assets and a run-bound inference capability; the Data Analysis node still chooses explicit bindings under the same access policy. No artifact is inferred from a legacy checkpoint path.
- The fixed workflow may transport an explicit `data_analysis_enabled` treatment from its launcher. `None` preserves composition behavior, `False` bypasses the Interpreter brief and analysis edge, and `True` requires a composed analysis binding. This is workflow routing only; the standalone Data Analysis input and its authorization contract are unchanged.
- `TrainedModelArtifact` is descriptive and immutable. It records checkpoint/config/plugin/construction/I/O identities but carries no Python callable or executable path. The approved inference capability owns reconstruction and emits an executor-certified receipt. For a run-scoped generated model, workflow inference resolves its plugin from the certified prior training run's plugin directory and verifies the recorded content digest; the current analysis iteration's plugin directory is not an authority for that prior model.
- Skill packs are trusted operator-approved Python code. Their existing process limits provide resource containment, not a security sandbox.
- Generated analysis is untrusted. The Linux v1 sandbox requires both `unshare` user/network namespaces and Bubblewrap. It exposes only the exact Python runtime, dependency environment, runner, immutable source/request, read-only authorized materializations, a private `/tmp`, and the writable invocation output directory. It clears inherited credentials/environment, omits the checkout and user home, creates PID/IPC/UTS namespaces, denies external network connectivity in the qualified runtime, applies CPU/address-space/file/process limits, monitors output count/bytes, and kills the process group on exit or timeout. Capability probing is mandatory and failure is closed. Local socket creation is not itself treated as network access; qualification verifies that an outbound connection from the isolated network namespace cannot be established.
- Before launching a campaign that permits generated analysis, qualify its actual execution user/environment using the [deployment readiness API and short execution witness](../../../docs/getting-started/installation.md#generated-data-analysis-programs). Successful reference skills do not establish generated-program readiness.
- The v1 sandbox does not claim a seccomp filter, cgroup accounting, arbitrary dependency installation, GPU access, or protection on hosts whose namespace/Bubblewrap probe fails. `RLIMIT_AS` bounds virtual address space, while RSS is observed separately; CPU time is not yet measured per process group. Linux `RLIMIT_NPROC` counts host-UID tasks (including threads) rather than namespace-local processes, so the executor preserves the observed pre-launch UID task baseline and permits only a fixed additional task headroom; process-group cleanup remains mandatory. Historical-model execution remains outside the sandbox; the sandbox receives only its certified prediction materialization.

## Dependencies

- **LLM**: three bounded schema-validated stages in a skill-only run: candidate selection, executable planning, and report synthesis. A generated-program run adds one bounded schema-validated source/declaration stage before executable planning. When promotion is explicitly enabled and a generated program completed, one bounded promotion decision is added; reuse does not regenerate source.
- **GPU**: optional. An enabled skill or caller-injected historical-inference capability may use one only within the caller's resource envelope.
- **External services**: none beyond the configured LLM provider; task data remain behind `TaskAnalysisCapability`.

### Continuing analysis allocation

`resource_envelope.wall_time_budget_s` starts before discovery/planning and is
shared by selection, generated code, plan repair, worker execution, optional
promotion and synthesis. Gateway request timeouts and retry waits consume its
remaining time; entering the skill loop does not reset it. An exhausted allocation
fails with a named boundary and cannot publish a late report. `budget_receipt.json`
records total wall time and completion/failure/exhaustion independently of the
report's skill-only compute totals. Completed report reuse does not start a new
allocation. Enforcement is cooperative request/worker timeout propagation, not
a process-killing watchdog; a non-cooperative blocking capability may return late
and its result is then rejected. Whole-process deadlines remain caller-owned.

Skill workers (`agent.data_analysis.executor._run_worker`: interface
resolution, parameter validation and execution) bind the allocation's absolute
expiry when the `analysis.worker` boundary admits them. Parent-side
request publication (fsync) is charged to the allocation; the per-skill
timeout still starts at process launch, and the worker stops at the earlier of
the two. Enforcement latency after that stop instant (or after the end of a
request publication that itself crosses expiry, because one fsync cannot be
interrupted) is one 0.02 s poll plus one `/proc` RSS sample, then
`terminate_observed_group`: SIGTERM, reaping the leader while waiting, so a
group that exits on SIGTERM costs only its exit time; a group still present
after the 1.0 s grace receives SIGKILL and the leader is awaited for at most
1.0 s more before a second SIGKILL. A process in uninterruptible kernel sleep
(D state) cannot be bounded by any signal. After the leader is reaped, the
post-loop check observes the process group once more; if any member is still
observable (a descendant that survived, or a killed descendant its new parent
has not reaped yet), a second `terminate_observed_group` round runs. It can add
up to one more 1.0 s grace plus SIGKILL to the bound above (the leader wait
returns at once because the leader is already reaped). Disposition precedence
(#1448): a disposition the supervisor decided in its loop (`timed_out`,
`memory_limit_exceeded`) is never replaced by that observation; only a worker
that exited on its own becomes `orphaned_process_tree`. The observation itself
is kept in `WorkerObservation.orphaned_process_tree` and, for executions, as
`SkillExecutionProvenance.host_details["orphaned_process_tree"] = true`
alongside `supervisor_disposition` (the key is absent when nothing was
observed). Unchecked parent work between two named boundaries (store publication,
materialization) is not interrupted; a `budget_receipt.json` overrun therefore
belongs to the interval ending at `last_boundary`. Measured for #1425 under
host I/O load with a 1.0 s allocation and a sleeping child: overrun before
this binding up to 3.8 s (5.8 s for a SIGTERM-ignoring child); after it, at
most 0.021 s beyond an uninterruptible publication (1.03 s when SIGTERM is
ignored).

Generated programs (`AnalysisCodeSandbox.execute`, reached through
`execute_generated_program`) follow the same binding under the
`analysis.generated_program` boundary: the absolute expiry is bound on entry,
so the capability probe and the fsync'd request publication are charged to the
allocation; the program timeout (`min(per_skill_timeout_s,
resource_request.wall_time_s)`, or less when the caller passes the remaining
allocation) starts at launch, and the program stops at the earlier of the two.
`GeneratedProgramResourceRequest.wall_time_s` and `max_host_memory_gb` must be
positive finite numbers. The shared schema validates both LLM drafts before
source publication and persisted executable declarations during
`load_generated_program`; NaN and either infinity are refused. An invalid
draft gets the existing bounded representation repair, which cannot replace a
resource decision with a different value. A caller-permitted fresh generation
may supply a corrected request. Positive finite requests across scales retain
their existing values, defaults, JSON schema and serialization; actual execution
still applies the caller's envelope and remaining allocation.

Old non-finite resource declarations remain immutable archive bytes, inspectable
through the canonical record decoder, but cannot be loaded as executable
`GeneratedAnalysisProgram` declarations. No legacy execution bypass, clamping or
archive rewriting is provided. This corrects invalid admission rather than
changing the record encoding version. The schema source participates in the
runtime identity below, so current reuse still requires the matching runtime
identity even for a finite archived program. Exact historical reproduction
retains the original framework/environment pin in the external experiment;
this admission change does not qualify an old profile for current execution.
Termination uses the same wrapper as skill workers,
`agent.data_analysis.process_termination.terminate_process_group`, which owns
the shared poll interval (`SUPERVISION_POLL_S`, 0.02 s), SIGTERM grace
(`TERMINATION_GRACE_S`, 1.0 s) and leader wait over the core
`terminate_observed_group` owner. `runtime_environment_identity`
(`generated_programs.py`) hashes the sandbox, this wrapper and the core owners
the sandbox calls directly: `core/runtime_control/process_group.py` (group
signalling and reaping), `core/execution_deadline.py` (allocation expiry) and
`core/training_seeds.py` (`NUMPY_SEED_MASK` for the program seed). A change to
any of them changes `runtime_environment_sha256`. A persisted generated program
whose recorded identity no longer matches fails closed on reuse (#1493, #1500).
`core/campaign_identity.py` and `core/durable_io.py` are not hashed: they only
validate path components and publish bytes atomically. The capability probe has a 10 s ceiling
(`PROBE_TIMEOUT_S`) and is also bounded by the remaining allocation, both in
`execute` and in the pre-materialization probe in `execute_resolved_action`. A
probe cut short by the allocation is a timeout, not missing isolation: the
invocation records status and `failure_type` `timed_out` without launching
generated code (no `worker_pid` is recorded, because none exists). A probe that fails before expiry still refuses with
`generated_code_sandbox_unavailable`.

The local historical-model inference worker
(`LocalPytorchHistoricalModelInferenceCapability.run_historical_inference`)
receives the allocation's absolute expiry as
`HistoricalModelInferenceRequest.deadline_monotonic_s`. Its clock starts
before input verification, artifact staging and the fsync'd worker request
publication, so all of them are charged to both the expiry and the per-skill
timeout: the worker stops at `min(deadline_monotonic_s, start +
per_skill_timeout_s)`. Unlike skill workers and generated programs, the
per-skill timeout here therefore does not start at launch. Termination uses the
same `terminate_process_group` wrapper, so a worker that exits on SIGTERM
costs only its exit time (#1480); the receipt status stays `timed_out`
(`inference_timeout`) or `failed` (`inference_host_memory_limit`). Measured with
a sleeping child replacing the worker and a 1.0 s publication stall: overrun
past the deadline 1.01–1.02 s before this change, 0.009–0.013 s after it
(about 1.01 s either way for a SIGTERM-ignoring child, which needs SIGKILL).

### Generated artifact paths

The generated function receives `output_directory`, the artifact certification
root. `ProducedArtifact.relative_path` must name exactly the file written relative
to that directory: writing `output_directory / "measurement.json"` declares
`measurement.json`, not `artifacts/measurement.json`. Subdirectories are allowed
only when actually created; symlinks and escaping paths remain rejected. Missing
files report the declared relative path without disclosing a private host path.

## No applicable authorized analysis

An empty skill/program selection is valid only with an explicit
`non_execution_reason`; an unexplained empty selection or a reason combined
with requested work is rejected. This is the planner's limitation, not a
scientific measurement or permission grant. The node persists an `AnalysisPlan`
with zero invocations and the reason, then a deterministic report with every
question unresolved, no inspected assets, no findings, and zero skill compute.
No task materialization, generated program, interface execution or synthesis
call occurs. The normal whole-node budget receipt includes discovery/planning
latency, and exact-input resume reuses the report. An executable plan cannot
also carry a non-execution reason. Downstream consumers receive the explicit
limitation; this must not be described as successful empirical analysis.

### Caller-selected preparation recovery

`DataAnalysisInput.recovery_policy` and the reference workflow's analysis-policy
file accept an `AnalysisRecoveryPolicy` object. `generated_program_retries` and
`plan_retries` count additional fresh attempts after the initial attempt and
its representation-only repair. Both default to one when no policy is declared;
zero disables fresh attempts for that stage. Counts are strict non-negative
integers. The plan allowance is shared across schema and binding-resolution
failures, rather than reset for each error class.

The policy is persisted with the input and contributes to standalone and
composed run identity. An explicit change requires a new workspace; it cannot
silently reuse a report produced under another policy. Policy omission preserves
existing identity serialization and default behavior. Recovery configuration is
excluded from the scientific planning prompt. Representation-only repair,
synthesis grounding, validation, access rules, and provider-error handling remain
unchanged. All additional attempts consume the original request deadline.
Experiment-specific historical values belong in the consumer repository; the
framework contains no experiment-name or revision-based selection.

### Bounded report grounding retry

Report synthesis validates citations against completed, covered SkillResults and their exact quantitative keys before constructing public findings. A failed grounding check permits one fresh synthesis from the same certified evidence within the existing whole-node deadline. It does not rerun skills, reset the budget, expand access, or silently rewrite a measurement. Repeated invalid citations fail closed. Both drafts and their validation errors are preserved in `synthesis_grounding_receipts.jsonl`; schema-only repair receipts remain separate. Question/finding/limitation references are checked by the same grounding validator.

## Current-run execution constraints

`DataAnalysisInput.constraint_context` supplies optional read-only execution
facts to structured generation and schema repair, including planning, program
generation, synthesis and promotion. It grants no data access. Present context
participates in input identity; absent context is omitted from serialization.
See the [disclosure contract](../../../docs/agent-reference/mechanisms/constraint-disclosure.md)
for the explicit historical transport and rendering requirements.

### Canonical numeric records

The [UTF-8 identity contract](../../agent/schemas/data_analysis/canonical-identity-contract.md)
owns strict non-finite encoding, typed record readback, legacy null limitations
and identity/prompt compatibility. `AnalysisRunStore` publishes those canonical
bytes; exact-input resume compares the same bytes and never treats an archived
null as a current non-finite measurement.
