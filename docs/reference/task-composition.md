# Task composition reference

**Authority**: `workflows/task_composition.py` — `_MANIFEST_KEYS` /
`_REQUIRED_KEYS`, resolvers, `compose_run_task_bindings` and
`bind_run_task_composition`. The optional Python package's capture, import and
transport mechanics live in [`core/local_code`](../../src/core/local_code/README.md).

If this page and that module disagree, the module is right. It is the single
authority; this page is a human-readable projection of it.

---

## What a manifest is

One YAML file. You point an entrypoint at it with `--task_composition`, and its
declarations are bound for the whole run.

Two properties worth knowing before you start:

- **Unknown keys are refused, not ignored.** A misspelled section name fails the
  run at startup rather than silently taking a default.
- **Paths resolve against the manifest's own directory**, never the working
  directory. A package is therefore relocatable.

There is **no `version` field**. (Recorded as a known gap — see
[DOC-F3](../audit/documentation_gap_audit.md#12-findings-recorded-deliberately-not-fixed-here).)

## Manifest sections

| section | required | what it declares | absence means |
|---|:---:|---|---|
| `task_data_path` | ✅ | how your data is read and deliverables written | **run refused** |
| `dataset_profile` | ✅ | partition count, anchor set, health peek set, opaque topology | **run refused** |
| `metric` | ✅ | the primary metric: declaration + implementation | **run refused** |
| `task_config` | ✅ | `task_description` + `forward_contract` | **run refused** |
| `task_health` | ✅ *(as a statement)* | the health family, or an explicit `none: true` | **run refused** — see below |
| `evaluation` | — | structured candidate selection, constraints and component meanings; shared agent rendering; advanced execution remains capability-gated | no evaluation identity key or added prompt bytes |
| `secondary_metrics` | — | a list of observational metrics | the run has none: no record keys, no rendered bytes |
| `proposal_blocks` | — | task science for the proposer's prompts | the proposer gets **no** task science |
| `implementor_blocks` | — | task science for the implementor's prompts | the implementor renders nothing |
| `interpretation_blocks` | — | task science for the interpreter's prompts | the interpreter renders no task blocks |
| `judge_blocks` | — | task guidance for LLM judges (see [Judge guidance and rubrics](#judge-guidance-and-rubrics)) | judges receive no task guidance; no fingerprint key added |
| `rubrics` | — | task-owned, versioned judge rubric files | the task offers no rubric; no fingerprint key added |
| `model_plugins` | — | the pack's model-plugin root + the model types it must produce | nothing bound; legacy discovery only |
| `loss_plugins` | — | the pack's loss-plugin root | nothing bound; legacy loss discovery only |
| `objective` | — | the task's **authoritative** training objective (overrides the planner) | no override; the planner's choice governs |
| `deliverable` | — | an indexed deliverable filename template | **run refused** unless the `task_data_path` implementation names its own artifacts — see below |
| `dynamic_observables` | — | quantities observed DURING training, once per epoch | the run observes none: `training_history.observations` stays `{}` |
| `static_observables` | — | quantities read off the TRAINED model after training | the run observes none: no record key, no rendered bytes |
| `parameter_rules` | — | deterministic constraints on configured parameter leaves | no task-declared parameter constraints |
| `data_analysis` | — | optional analysis topology plus a caller-owned policy/config reference | no brief call, analysis node, report, or identity change |
| `inference_preflight` | — | bounded verification after an inference-only structural refusal | `mode: bounded_measurement`, `max_batches: 3`; resolved policy is pinned |
| `preflight_estimator` | — | installed, versioned structural-estimation provider | native `registered-state-v1`, always pinned |
| `prompt_renderer` | — | installed, versioned rendering provider | native messages and existing identity serialization |
| `code_package` | — | one finite, content-pinned set of task-local Python files | existing independent file loading and identities, without task-relative helper imports |

### Why `task_health` is required but may say "none"

Omitting the section and declaring `none: true` are *different states*.

Omitting the section refuses composition with `TaskCompositionError`
("missing required section(s) ['task_health']"), like any other required
section. The uncomposed binding state (`LEGACY_OMITTED`) is neutral: it resolves
no Health family and no plugins. A manifest cannot express that state; it must
state either a `config:` path or the named absence `none: true`.

```yaml
task_health:
  none: true        # explicit: this task declares no health family
```

Declaring both `none: true` and `config:` is refused. Without `none: true`,
`config` must be a non-empty string naming an existing file (resolved against the
manifest directory); a missing file is refused rather than replaced by another
task's Health family.

### Optional scoped storage provenance

The bound `task_data_path` may implement
`TaskStorageReadScope.storage_read_scope(data_dir, scope) -> StorageReadScope`
from `execute_tools.task_data_path`. This is an optional Python capability;
it adds no manifest key and leaves the four-method `TaskDataPath` unchanged.
The training engine calls it with the transported opaque training scope when
closing the epoch-zero setup window, after constructing the dataset and loader.
The task describes reads performed during that window, not later lazy reads.
The framework validates the result before recording it.

| `StorageReadScope` field | contract |
|---|---|
| `file_paths` | Tuple of absolute paths to the scoped source files. |
| `expected_on_disk_bytes` | Nonnegative physical/on-disk byte estimate for the scoped setup read, including compression and partial reads; never the decoded array size. |
| `process_read_bytes_scope` | `complete`, `incomplete`, or `unknown`; defaults to `unknown`. |
| `process_read_bytes_reason` | Optional nonempty explanation of incomplete/unknown coverage; defaults to `None`. |

`complete` is an attestation that the calling process's `/proc/self/io`
`read_bytes` counter covers the declared setup reads on the active storage
backend. A readable counter, local-looking path, or filesystem name alone
cannot establish this. Reads performed by another worker or storage service
are `incomplete`; a task without evidence must leave coverage `unknown`.
For example, a task that delegates reads can return:

```python
return StorageReadScope(
    file_paths=tuple(str(path.resolve()) for path in scoped_source_paths),
    expected_on_disk_bytes=scoped_physical_bytes,
    process_read_bytes_scope="incomplete",
    process_read_bytes_reason="Storage reads are performed by the loader service.",
)
```

The session records the raw process-counter delta in
`bytes_read_from_storage`; its historical field name does not imply complete
coverage. Only declared `complete` coverage, an available nonnegative delta
and positive scoped on-disk bytes permit classification: a delta at least
`0.5 * expected_on_disk_bytes` means `cold_first_access`, otherwise
`warm_page_cache`. Missing or decreasing counters and unknown byte bases yield
`unknown`. No task-name or filesystem-name switch chooses this result.

`RuntimeObservation.storage` persists `process_read_bytes_scope`, the task's
`process_read_bytes_reason`, `cache_state`, and `cache_state_unknown_reason`.
The unknown reason preserves the task explanation for incomplete/unknown
coverage, or identifies undeclared coverage, an unavailable/decreasing counter,
or an unavailable scoped byte basis. New records retain `expected_raw_bytes`
as an alias of `expected_on_disk_bytes` for older readers; `total_file_bytes`
continues to describe whole-file sizes, not the scoped read estimate.

Without the capability, the composed path records an empty file claim and
unknown coverage. Existing capability implementations that only provide files
and bytes remain valid and now explicitly record unknown coverage. Legacy
scopes without a coverage declaration are also unknown. This changes cache
provenance without changing current admission, calibration identity or prior
lookup. The native planner includes recent records in its history JSON, so it
sees the corrected metadata even though the measured training-phase summary
is unchanged. Historical prompt reproduction requires an explicitly qualified
consumer-owned rendering profile. Historical observations are not rewritten. The process counter remains
aggregate evidence and can include unrelated reads; this capability does not
provide per-file tracing or a counter for remote workers.

### Optional Data Analysis capability

Enable the reference workflow edge with one explicit config reference:

```yaml
data_analysis:
  enabled: true
  config: ./declared/data_analysis.yaml
```

The bound `task_data_path` object must also implement the sibling
`TaskAnalysisCapability` protocol: it authorizes/materializes a validated
request and exports only the resulting certified view. This does not widen the
ordinary `TaskDataPath` contract. The analysis config supplies the workflow
caller's scientific framing, safe asset descriptors, access policy, resource
envelope, and allowed packs. For example:

```yaml
schema_version: 1
scientific_goal: Characterize the authorized measurements before modeling.
input_description: One numeric sensor measurement per example.
target_description: A continuous response, visible only where policy allows.
scientific_constraints:
  - Do not infer conclusions about hidden evaluation labels.

available_assets:
  - asset_id: validation-values
    asset_type: dataset
    description: Safe descriptor for the validation measurements.
    location:
      kind: workspace_artifact
      artifact_ref:
        logical_ref: task-assets/validation-values
        sha256: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
        media_type: application/x-task-data
    provenance:
      producer: task-package
    authorized_scope:
      kind: artifact_intrinsic
      split_id: validation
      description: Validation split.
    split_id: validation

# One task/caller-declared ceiling. Historical model IDs are added only after
# completed records are certified inside the same chain workspace and task
# composition. Their training iteration names differ from the current one.
declared_scope:
  raw_input_asset_ids: [validation-values]
  historical_model_asset_ids: []

access_policy:
  policy_id: validation-characterization
  policy_version: 1
  purpose: Characterize authorized validation inputs.
  split_rules:
    - split_id: validation
      data_visible: true
      targets_visible: false

resource_envelope:
  wall_time_budget_s: 300
  per_skill_timeout_s: 60
  preferred_device: cpu
  sampling_policy:
    mode: representative
    max_items: 5000
    strategy: uniform
    # Optional. Omit `seed` to derive the sampling seed from the run seed
    # (recorded per run); a declared seed is used exactly and shown to the LLM.
    seed: 17

builtin_skill_packs: [core-analysis]
external_skill_packs: []
# Optional workflow policy; default false. Does not grant data access.
allow_generated_skill_promotion: false
report_schema_version: 1
```

`declared_scope` is required for enabled Data Analysis. It identifies only
task/caller-declared raw-input assets and immutable, certified prior models.
The fixed workflow appends all eligible models from earlier completed
iterations of the same chain workspace in completion order; a failed or
legacy checkpoint is never guessed into this list. The declaration is a
ceiling, not a second access grant. `AnalysisAccessPolicy`, asset scope, skill
slots, and materialization independently enforce every read. Ground truth and
previously persisted prediction datasets are not Data Analysis source objects.
Task-owned inference may apply an eligible model to selected raw input and
produce a transient prediction, without exposing target to the inference
worker.

The fixed workflow accepts one per-run inline directive, for example
`--analysis_source_prompt "lock: raw=validation-values; models=last_rounds:2"`.
`raw=all` selects all declared raw inputs. `models` may be `all`, `none`,
`last:N`, `last_rounds:N`, or `ids:<comma-separated model asset IDs>`.
`last:N` counts models, while `last_rounds:N` counts previous workflow
iterations, including iterations that produced no model; it requires a declared
chronological iteration history. An absent flag or `auto`
lets the agent choose within the declared scope; it does not enable target or
saved-output access. Standalone callers use the same `apply_source_prompt`
resolver or pass the equivalent typed `DataAnalysisInput.source_scope`.
When a selected raw input has a task-certified model-compatible input
derivation, that derived asset is included only if it was also declared as a
raw-input asset and its provenance names the selected parent. This lets a
prior model consume its exact candidate-compatible view without requiring
the user to guess a future asset ID; it does not admit arbitrary processed
data or model outputs.
The resolved scope participates in input/run identity and is checked before
planning and again before materialization. Unknown IDs and ambiguous text are
refused. No filesystem path, advice or literature finding is access authority.

An external pack uses the public `SkillPackRef` shape under
`external_skill_packs`; its `pack_root` is resolved relative to the analysis
config file, while its manifest and optional environment lock are content
pinned. Discovery validates manifests without importing implementations.
When `allow_generated_skill_promotion` is true, the workflow passes the existing
Data Analysis input opt-in through its typed edge. Only a successfully executed
generated program can be considered for run-local promotion, and promoted code
remains sandboxed and untrusted. The default false state does not alter the
legacy composition identity.

For active analysis of a model trained in an earlier workflow iteration, the
caller may additionally name `historical_inference_base_asset_id` in this
analysis config. It must identify one task-owned dataset asset in
`available_assets`, and `access_policy.allow_model_inference` must be true.
The task data path must implement the optional
`TaskHistoricalInferenceInputCapability` sibling. Given a digest-verified
trained-model artifact, its exact model config, and the declared base region,
that sibling derives a candidate-compatible input asset and certifies that its
scope remains within the base region. It cannot grant visibility or perform
materialization. The normal validated plan must still bind both the derived
input and exact model asset, and the existing access policy still controls
data and prediction visibility. No prior model is guessed from checkpoint
names: only `trained_model_artifact_ref` on validated earlier training records
is eligible. The workflow exposes the latest artifact-bearing tuning output's
certified models, without scoring or ranking them for the planner. The absent
field preserves the previous workflow identity and behavior.

`enabled: false` is a named no-analysis state and may declare no `config`.
Both an absent section and this state preserve the pre-analysis composition
fingerprint and workflow behavior. When enabled, the normalized analysis
policy, safe assets, resource/sampling policy, and pack content identities join
the task-composition fingerprint. Absolute config and pack paths remain
diagnostic provenance only.

The Interpreter then receives `analysis_brief_requested=true` and generates a
separate typed brief stage. The first/legacy interpretation call is unchanged.
The workflow passes the brief through a typed adapter; neither the adapter nor
the Data Analysis Agent mines interpretation prose or treats asset presence as
authorization.

### What `deliverable` absence means

A composed manifest must satisfy one of two shapes:

1. it declares `deliverable:` (an indexed filename template), or
2. its `task_data_path` implementation names its own artifacts (a
   module-level `deliverable_name`).

A composed manifest with neither is refused at composition with
`TaskCompositionError` ("declares no 'deliverable:' section and its
task_data_path ... does not name its own artifacts"). No indexed template is
inferred.

At runtime `resolve_deliverable_naming` (`execute_tools/deliverable_spec.py`)
returns the bound naming when `deliverable:` was declared. For a composed task
that names its own artifacts and declares no `deliverable:`, it raises
`DeliverableNamingNotApplicableError`: no indexed template exists for that run.
Callers that can proceed without one use `active_deliverable_naming`, which
reports the absence as `None`.

## Declaring code: `module:` versus `file:`

Any section that names an implementation takes exactly one of:

```yaml
task_data_path:
  module: my_package.data_path      # importable dotted module
  symbol: MyTaskDataPath
  id: my_task                       # optional cross-check against the class's own id
```

```yaml
task_data_path:
  file: ../plugins/my_data_path.py  # arbitrary path — out-of-tree
  symbol: MyTaskDataPath
```

Supplying both, or neither, is refused.

A **`file:` reference is how a task lives outside the SIDERIUS tree.** Its content
is hashed and that hash joins the run's semantic fingerprint, so editing the
plugin between a run and its resume is detected rather than silently accepted.
`module:` references carry no digest.

For a `file:` plugin that needs sibling helpers, use the optional
[`code_package` declaration](#shared-task-local-python-code). It adds the
declared helper set to code identity; it does not make `module:` dependencies
content-pinned or turn the consumer repository into an installed package.

The `id:` on `task_data_path` is optional and is only a cross-check: if given, it
must equal the implementation's own declared id, and a mismatch is refused.
For an already registered task data path, differing loader module names are accepted only when the defining class name, resolved source path (`Path.resolve()`) and captured content digest match; registered identities and fingerprint serialization remain unchanged.

## Shared task-local Python code

Use this only when your file plugins share Python modules. Keep the simpler
single-file form when they do not. There is one optional package per composition:

```yaml
code_package:
  root: .                         # relative to this manifest
  files:                          # paths relative to root; explicit, no globs
    - runtime/scope.py
    - runtime/data_path.py
    - plugins/metric.py

task_data_path:
  file: runtime/data_path.py       # existing file references remain manifest-relative
  symbol: MyTaskDataPath
metric:
  declaration: declared/metric.json
  implementation:
    file: plugins/metric.py
    symbol: MyMetric
# Other required task sections are unchanged.
```

`data_path.py` can use `from .scope import MyScope`; `metric.py` can use
`from ..runtime.scope import MyScope`. Both receive the same class object
within that captured package, rather than two independently loaded copies.
The [modular synthetic example](../../examples/synthetic_masked_regression/modular/README.md)
demonstrates this through actual data/metric, model/loss, Health, observable and
scoreability interfaces.

- List every selected Python entry and helper inside the package root. Members
  must be normalized relative `.py` paths with Python-identifier components.
  Duplicate names, traversal, module/package collisions, missing files and
  symlinks escaping the root are refused. Directory scans exclude unlisted
  members; explicitly requesting one refuses instead of falling back.
- Nested and parent-relative imports are supported within that finite set.
  `__init__.py` executes only if explicitly listed; implicit namespace parents
  do not search the filesystem for extra code. Installed framework and
  third-party dependencies still use the checkout's frozen environment.
- Existing `file:`, model/loss directory and Health references keep their own
  resolution rules. The package does not change their path bases. Files outside
  the declared root retain their existing loading rules; they are not
  automatically added to the package.
- Every declared member contributes its name and captured SHA-256 to package
  identity, even if not imported yet. Editing a helper changes the composition
  fingerprint. Relocating unchanged files and relative declarations does not.
  Data, configuration files and outputs are not Python members; their existing
  task/configuration contracts remain separate.

The parent executes captured source bytes. Before a new framework child loads
selected code, it checks **all** members against the parent's captured hashes;
it must not silently capture a new revision. Transport contains paths and hashes,
not copied source or datasets, in the configured workspace's `task_code/`
directory. Normal launchers establish that workspace; a programmatic caller
must bind an explicit workspace before creating subprocess transport. In-memory
composition alone does not create that transport file. Do not add the consumer
checkout to `PYTHONPATH` or modify SIDERIUS to make imports succeed.

A declared modular model reused by the workflow retains its original selected
source rather than becoming an orphan one-file copy in the generated library.
Validator execution and its entry-source checks use the captured entry; the LLM
review does **not** recursively review every helper. Generated models remain the
existing single-file producer path, not a new modular code-generation feature.

### Missing or changed package code

`LocalCodeError` identifies a declaration, member or pin refusal. The supported
workflow/chain treats it as `code_package_integrity`, halts with exit code 3 and
preserves available diagnostics; it is not a bad candidate to retry, a measured
resource failure or a scientific Health rejection. Ordinary candidate errors
retain their existing handling.

Restore the exact declared files to continue the same captured run. For an
intentional code change, compose it again and start a fresh workspace with the
new identity. Do not edit persisted hashes or re-stamp old results to conceal
the change. See [workspaces and resume](../guides/workspaces-and-resume.md).

This is reproducible code selection, **not a Python security sandbox**. It does
not prevent arbitrary file access or recover exceptions suppressed by task or
third-party code. A killed process or unavailable diagnostic storage can also
limit the recorded explanation; missing evidence is not a scientific result.

## Section shapes

```yaml
task_data_path:
  file: ./plugins/my_data_path.py
  symbol: MyTaskDataPath
  id: my_task                                  # optional

dataset_profile:
  config: ./declared/dataset_profile.json

metric:
  declaration: ./declared/metric_spec.json
  implementation:
    file: ./plugins/my_metrics.py
    symbol: MyMetric

secondary_metrics:                             # optional; ORDER IS SEMANTIC
  - declaration: ./declared/metric_macro_f1.json
    implementation:
      file: ./plugins/my_metrics.py
      symbol: MacroF1Metric

task_health:
  config: ./declared/task_health.yaml          # or `none: true`

task_config:
  config: ./declared/task_config.yaml

proposal_blocks:                               # optional
  config: ./declared/proposal_blocks.yaml
implementor_blocks:                            # optional
  config: ./declared/implementor_blocks.yaml
interpretation_blocks:                         # optional
  config: ./declared/interpretation_blocks.yaml
judge_blocks:                                  # optional; or `none: true`
  config: ./declared/judge_blocks.yaml
rubrics:                                       # optional; order is not semantic
  - config: ./declared/rubrics/plausibility_v1.yaml

model_plugins:                                 # optional
  dir: ./plugins                               # resolved, content-identity-pinned
  require: [my_reference_model]                # model types this root MUST produce
loss_plugins:                                  # optional
  dir: ./plugins                               # no `require` — losses resolve by name
objective:                                     # optional — exactly one form
  config:                                      # framework-provided objective
    loss_type: ce
    reduction: mean
# objective:                                   # task-owned objective instead
#   implementation:
#     file: ./plugins/my_exact_loss.py
#     symbol: PLUGIN_LOSS_TYPE                 # plugin's self-declared loss name

parameter_rules:                               # optional; omitted = agent-controlled
  train_config.batch_size:
    exact: 1
  train_config.epochs:
    range: {min: 1, max: 20}                   # inclusive; either bound may be omitted
  model_config.hidden_dim:
    allowed: [128, 256, 512]
  model_config.num_layers:
    predicate: odd_integer                     # registered deterministic predicate

deliverable:                                   # only if the task names artifacts by index
  prefix: my_task_output
  extension: npz
  index_width: 4

dynamic_observables:                           # optional; ORDER IS SEMANTIC
  - name: validation_accuracy                  # the key the series is stored under
    implementation:
      file: ./plugins/my_observables.py
      symbol: ValidationAccuracy               # a DynamicObservable subclass
static_observables:                            # optional; ORDER IS SEMANTIC
  - name: trained_weight_norm
    implementation:
      file: ./plugins/my_observables.py
      symbol: TrainedWeightNorm                # a StaticObservable subclass
```

Notes:

- `task_data_path` accepts only the keys `file`, `module`, `symbol`, `id` and
  `config`. The optional `config:` is a mapping of keyword arguments passed to
  the implementation's constructor; the framework knows none of its field
  names. A value of the exact form `{ref: <path>}` is resolved against the
  manifest directory (like every other manifest ref) before construction; every
  other value passes through verbatim:

  ```yaml
  task_data_path:
    file: ./plugins/my_data_path.py
    symbol: MyTaskDataPath
    config:
      manifest_path: {ref: ./data/manifests/train.csv}   # resolved path
      batch_hint: 32                                     # passed verbatim
  ```

  `TaskCompositionError` refusals include: a `config` that is not a mapping; an
  empty, whitespace-only or non-string key; a `ref` envelope with any sibling
  key; a `ref` that is not a non-empty string; a `config` declared against a
  `symbol` that resolves to an already-constructed instance; a key the
  implementation's constructor does not accept; and a constructor that raises. The authored `config` mapping (with
  unresolved `ref` strings, never absolute paths) enters the semantic
  fingerprint as `task_data_path_config` when non-empty, so changing it is a
  semantic change while relocating the package is not. An absent or empty
  `config` adds no fingerprint key.
- `objective` takes exactly one of `config` or `implementation`.
  `objective.config` is validated as a `LossConfig` (unknown keys refused) and
  cannot select `loss_type: custom`. A custom objective uses `implementation`
  with a `file:` ref, not `module:`, so its contract is validated before import
  and its bytes are pinned; it also requires `supervision_target` and
  `custom_loss_applicability` in the task's `forward_contract`.
- `model_plugins` (without `none: true`) requires `dir` and a non-empty
  `require` list of non-empty strings; a missing or empty `require` is refused,
  because an unresolvable plugin would otherwise be indistinguishable from an
  empty root. A required model type the root does not produce is refused by
  name; the resolved model plugins' content identities join the fingerprint.
  `loss_plugins.dir` must resolve to an existing directory.
- Named absence (`none: true`) is accepted by these optional sections, with the
  same effect as omitting the section:
  - `proposal_blocks`, `implementor_blocks`, `interpretation_blocks`: renders no
    task blocks. The section must be exactly `{none: true}` or exactly
    `{config: <path>}` (the same rule as `judge_blocks`): `none` beside
    `config` (whatever its value), `none` with a value other than `true`, and
    any other key are refused with `TaskCompositionError` naming the section.
  - `model_plugins`, `loss_plugins`: binds no plugin root. `none: true` beside
    `dir` is refused.
  - `objective`: no task override; the planner's choice governs. `none: true`
    beside `config` or `implementation` is refused.
  - `judge_blocks`: see [Judge guidance and rubrics](#judge-guidance-and-rubrics).
  - `task_health` (required): see
    [Why `task_health` is required](#why-task_health-is-required-but-may-say-none).
- `secondary_metrics` **order is semantic** — it participates in the composition
  fingerprint and the record stamp. Duplicate ids, or a secondary whose id
  collides with the primary's, are refused.
- `parameter_rules` constrains leaves under `model_config`, `train_config`, or
  `loss_config` through dotted paths. Each path declares exactly one of `exact`, `range`, `allowed`,
  or `predicate`. `exact` supplies the executed leaf value even when the agent
  omitted it; the other forms validate the agent's choice. Only `exact` may be
  null (`{exact: null}` locks a null value); a null `range`, `allowed` or
  `predicate` is refused rather than read as an exact-null lock. `range`
  bounds must be JSON/YAML numbers: booleans and numeric strings are refused
  rather than coerced. `exact` and `allowed` values must be finite at any
  nesting depth (`inf`, `-inf` and `NaN` are refused), like `range` bounds.
  A self-referencing YAML anchor or nesting deeper than 64 levels is refused
  the same way; reusing one alias in two places is fine.
  Write exponent bounds with a decimal point in YAML,
  for example `1.0e-5`, not `1e-5`: YAML 1.1 reads `1e-5` as a string, which
  is then refused. Predicate names
  must be registered with `register_parameter_predicate`; executable Python
  expressions and raw lambdas are not accepted in YAML. The complete rule set
  is part of the composition fingerprint, so changing it requires a fresh
  comparable workspace. A declared objective remains the sole owner of
  `loss_config`, and a parameter rule targeting that subtree is refused.
  The independent epoch ceiling remains a safety authority: a rule that would
  raise `train_config.epochs` above it is refused rather than weakening it.
  Training rule targets are checked against the execution `TrainConfig` fields
  when declarations are loaded and again at effective-rule resolution. Unknown
  targets such as `train_config.num_epochs` and `train_config.train_portion`,
  unknown nested fields, and descent through scalar fields are refused with the
  offending path. Use `train_config.epochs` for an epoch lock; sampling remains
  owned by workflow `--train_portion` / `--formal_train_portion`. Nested fields
  are recognized across the optional `lr_schedule` union, while the schedule's
  existing typed schema still owns selected-variant and value validation.
  An exact lock may supply an omitted valid leaf; optional parent mappings must
  already exist for nested writes. `train_config.lr_schedule: {exact: null}`
  remains supported. Loss rule targets are checked the same way against the
  fields of the execution `LossConfig`; a misspelled field such as
  `loss_config.gammmma` is refused instead of being dropped when the loss is
  built. Loss-field rules constrain values only while their fields are active;
  they do not constrain the planner's choice of `loss_type`. If rules fix the
  type (`exact` or singleton `allowed`) to a route that nullifies a constrained
  field, declaration/combined ownership validation refuses that **dead rule**.
  Otherwise a planner-selected inactive field is accepted: its rule is neither
  applied nor evaluated, even when its value is omitted. For example, a beta
  lock is inactive for focal loss but applies to a later smooth_l1 attempt.
  The shared resolver logs each inactive rule; effective plans and persisted
  `ExperimentRecord.inactive_parameter_rules` carry typed receipts with path,
  owner, selected loss type, rule and `inactive_for_selected_loss` reason.
  Planner history preserves these receipts in both full and condensed records.
  All rule kinds follow this policy, including exact null/false. A strict plan
  with no type uses the `LossConfig` default; a proposal with no type defers
  activity until a type is selected. Receipts are recomputed on resolution,
  never inherited as authority from planner-supplied metadata.
  Custom-loss plugin hyperparameters are not transported through
  `loss_config` (the plugin executes its `PLUGIN_LOSS_CONFIG_CLASS`
  defaults), so a rule naming one, such as `loss_config.snr_threshold`, is
  refused. `model_config` targets are checked against the configuration
  class of the executed model (a built-in config class or the plugin's
  `PLUGIN_CONFIG_CLASS`). The executed model is `--force_model` when it is not
  `auto`, else the plan's top-level `model_type`; the nested
  `model_config.model_type` is only a mirror that planning overwrites with the
  executed model. Plugin configs keep Pydantic's default of ignoring unknown
  keys, so a misspelled lock such as `model_config.segmentaton_size` is
  refused instead of being dropped; a config declared with `extra="allow"`
  keeps unknown keys and accepts them. A lock on a field the executed model
  does not declare refuses that plan. A `model_config.model_type` rule is
  judged against the executed model: an exact lock that names another model,
  or an `allowed` list without it, is refused; it never selects the model.
  With a fixed `--force_model`, the tuner resolves the `model_config` rules
  once at launch against the forced model, before any LLM call or attempt:
  an unknown target, a `model_config.model_type` rule of any kind that the
  forced model cannot satisfy, or an exact value that another declared rule
  on the same path rejects is refused there. The forced model's own field
  constraints (for example `ge=1000` on a config field) are not evaluated at
  launch; they are checked when each attempt builds the config. Rules on
  values the planner chooses later are still checked per plan.
  Without a fixed model, the tuner checks each plan and refuses a
  `model_config` rule when the executed model has no registered config class.
  A proposal baseline judges `model_config` rules against the proposed model
  (`model_name`), not a template base the baseline names; that model has no
  config class before implementation, so its target check is left to the
  tuner.
  The same target check refuses a boolean `exact` value, or a boolean member
  of `allowed`, when the consuming field does not accept a boolean (for
  example `train_config.batch_size: {exact: true}`), because Pydantic would
  execute it as `1` or `0`. Boolean fields such as `train_config.drop_last`
  keep boolean rules.
- A workflow may add a second rule set through
  `--workflow_parameter_rules '<json>'`, using the same shape. Task and
  workflow rules are enforced together: the workflow may narrow a task rule
  but cannot escape or overwrite it. Omission keeps the workflow
  unconstrained. For example, a campaign can lock a task-supported window
  size without changing the static task package:

  ```bash
  --workflow_parameter_rules \
    '{"model_config.segmentation_size":{"exact":40000}}'
  ```

  A different workflow can leave the value agent-controlled while enforcing
  an admissible set:

  ```bash
  --workflow_parameter_rules \
    '{"model_config.segmentation_size":{"allowed":[20000,40000,50000]}}'
  ```

  The validated canonical rule set is part of the workspace run identity, so
  changing it requires a fresh workspace. This is deterministic enforcement,
  not prompt advice: `exact` controls the executed value; `range`, `allowed`,
  and `predicate` reject a non-conforming proposal. In a composed workflow,
  the same typed rules now reach the Proposer before its baseline resource
  preflight: an `exact` value becomes part of its persisted effective
  `baseline_config` before `ProposalOutput` validation, including when that
  leaf was omitted or differently authored by the LLM. Other
  rules validate baseline fields the Proposer supplied; an omitted non-exact
  field remains agent-controlled and is checked on the tuner's final plan.
  No task-specific default is invented, and an unconstrained caller keeps the
  previous behavior. Serialization keeps only the active rule kind, so a
  validated rule survives the Literature/Data Analysis → Proposer typed
  projections and later validation without turning inactive optional fields
  into additional declarations. `{"exact": null}` remains an explicit exact
  rule; it is not equivalent to omitting a rule.
- `dynamic_observables` / `static_observables` are the two **observable**
  families (`R-OBS-1`, `D-BUD-16`). The split is a **type**, not a naming
  convention: an implementation subclasses either
  `execute_tools.observables.DynamicObservable` (`reset` / `update` / `value`
  — fed the per-epoch validation pass, producing one value per epoch) or
  `StaticObservable` (`compute` — called once, with the trained model). The
  composition **refuses** a manifest that lists one under the other's section,
  so a declaration cannot misstate when its arithmetic runs.
- Observable **names must be unique across BOTH sections** — they are the keys
  the persisted series, the record mapping and the report table all join on.
- Observables are **observational**. They are hidden from the planner, never
  ranked against the primary metric, and never a budget or selection signal.
- Observables reach the training subprocess through the manifest the parent
  already transports (`--task_manifest`); the child composes them through this
  same authority. Nothing new crosses the process boundary — an observable is
  a live object with per-epoch state, which no argv could carry.
- A declared observable with an ordinary error or non-finite value is an
  **absence**, never a sentinel: its value is dropped and the training attempt
  succeeds. A dynamic series that is shorter than the epoch axis (an observable
  that failed in some epochs only) is dropped whole rather than padded.
  Named code-package integrity refusals are different: they propagate and halt
  the workflow rather than being hidden as an absent observation.
- A metric implementation must be an `EvaluationMetric` and may not rewrite the
  `id` declared in its declaration file.
- `deliverable` is `extra="forbid"`: a misspelled key is refused rather than
  falling back to a template.
- An empty `task_description` is refused.
- **Planner builtin offers follow declared ModelIO compatibility.** Composed runs
  require normalized output semantic/temporal facts. The planner filters builtins
  through execution's existing compatibility rule and refuses contradictory
  concrete fixed-model declarations. A declared objective is displayed exactly
  and remains deterministically authoritative, not a loss-exploration lever.
  Custom-loss registration and earlier dummy tests are not task-specific
  prediction/target compatibility certification; their existing routing is
  unchanged, and fuller custom compatibility declarations remain pending.
- **An `objective.implementation` file must export all three loss-plugin symbols** —
  `PLUGIN_LOSS_TYPE`, `PLUGIN_LOSS_CONFIG_CLASS` and `PLUGIN_LOSS_CLASS` — even
  though the manifest names only the first. The section is checked against the
  same contract the loss registry enforces, so composition refuses at startup
  and names the missing symbol.

  > **Behaviour change.** Before this check existed, a manifest naming a plugin
  > that exported only `PLUGIN_LOSS_TYPE` composed successfully and the run
  > died much later, at admission, with `Custom loss ... not found in
  > LOSS_REGISTRY` and a remediation line telling you to run the implementor —
  > wrong advice for a declared pack plugin. Such a manifest now fails to
  > launch. That is the same defect surfacing earlier and with the real cause;
  > the fix is to export the two missing symbols, not to revert the check.

## Judge guidance and rubrics

Both sections are optional and independent. Owner:
`workflows/judge_task_composition.py` (section shapes); schemas:
`agent/schemas/judge_task.py`. The composed value is
`RunTaskComposition.judge_task: JudgeTaskDeclarations | None`; it is `None`
when `judge_blocks` is absent or `none: true` **and** `rubrics` is absent or
`[]`. `judge_blocks: {none: true}` is accepted only when `none` is the sole
key; `none: true` beside `config` (or any other key) is refused. Consumers
(judge prompts, rubric strategies) are separate changes; this section only
declares and identifies the inputs. `judge_guidance_sha256(blocks)` is the
identity of declared guidance that judge requests carry as
`task_guidance_sha256`.

`judge_blocks.config` names a YAML mapping validated by `JudgeTaskBlocks`
(`extra="forbid"`, every key optional):

```yaml
evaluation_guidance: >-
  A result is only credible when the residual spectrum is flat above 1 kHz.
failure_signatures: >-
  Near-zero loss with a constant output indicates collapsed training.
```

Each `rubrics[i].config` names a YAML (or JSON) mapping validated by
`RubricSpec`:

```yaml
schema_version: siderius.rubric/v1
id: plausibility                 # ^[a-zA-Z][a-zA-Z0-9_-]*$
version: "1"
scale_min: 1                     # integers; scale_min < scale_max, span <= 100
scale_max: 5
criteria:                        # 1..32 entries; names unique within the rubric
  - name: physical_consistency
    description: Respects conservation laws stated by the task.
    weight: 2.0                  # 0 < weight <= 100
  - name: novelty
    description: Differs materially from earlier candidates.
    weight: 1.0
```

A rubric is **not a metric**. It has no direction and no total, never enters
`MetricOrder`, records' score fields, Health or stop conditions. A judge
returns integers per criterion; framework code computes any weighted total.
When an `evaluation` rubric component or `rubric_balance` selection names a
rubric, the rubric is rendered to agents as natural-language guidance. No
framework step judges trained candidates against it. Ranking keeps using
`deterministic_ranking`
([rubric guidance](../../src/execute_tools/evaluation-contract.md#rubric-guidance)).

Identity and refusal rules:

- Every entry accepts only the key `config`; a section of the wrong type, an
  unknown key, a missing file, a non-mapping file or a schema violation fails
  composition with `TaskCompositionError` (`judge_blocks/rubrics could not be
  composed: ...`).
- Bounds (`RubricSpec`): 1–32 criteria, `0 < weight <= 100`,
  `0 < scale_max - scale_min <= 100`. Duplicate criterion names within a
  rubric are refused, as is the same `(id, version)` declared by two rubric
  files.
- `rubric_sha256(spec)` is the sha256 of the validated spec's canonical JSON
  (sorted keys, compact separators). A consumer binds a rubric by
  `RubricRef(id, version, sha256)`; `resolve_rubric_ref` raises
  `RubricRefError` with `reason="unknown_rubric"` or
  `reason="digest_mismatch"`. Changing a rubric's content therefore requires
  a new `version`; a reference to the old digest is refused, never silently
  rebound. Formatting-only edits that leave the validated content unchanged
  keep the digest.
- Fingerprint: when declared, the semantic payload gains `judge_blocks` (the
  validated guidance) and/or `rubrics` (each rubric's `RubricRef`, sorted by
  `(id, version)`, so reordering `rubrics` does not change it). When neither
  is declared no key is added. The full fingerprint still moves with the
  estimation assembly on any framework revision that edits a file it hashes
  (see [Structural preflight estimation](#structural-preflight-estimation)), so
  "unchanged" holds for the semantic payload excluding `preflight_estimator`,
  not for the full fingerprint across revisions.
- Launch binding: the declaration files are pinned as roles `judge_blocks` and
  `rubric[<index>]` (`workflows/reviewed_launch_binding.py`).

## Beyond the manifest: `--data_dir`

A composed run **requires** `--data_dir`. Without it,
`bind_run_task_composition` fails closed with `CompositionDataRootMissing`
before any LLM call or GPU work. The root is validated through
`bind_physical_data_root`; a missing, empty or non-directory root is
refused before any child subprocess is spawned. There is no import-time data
directory fallback.

That same root is what the run's **measurement capability** is resolved
against, and the capability carries the composed task's own identity (its
`task_data_path:` `id`). The launch guard's "can this environment measure?"
verdict is therefore about the dataset the run actually reads, and a refusal
names that task.

A run without a task composition is refused ("a task composition is required;
the framework does not select a scientific task").

## Things the manifest does *not* declare

| thing | how it is supplied instead |
|---|---|
| framework health policy | packaged default via `execute_tools.health_checks.config.default_health_policy_path()`; omitted override selects it (science stays task-owned) |
| data scope, budgets, rounds | CLI flags — see [entrypoints](entrypoints.md) |
| the physical data root | `--data_dir` (below) |

Model and loss plugins *are* manifest-declarable (`model_plugins:` /
`loss_plugins:` above). The `SIDERIUS_PLUGIN_DIRS` / `SIDERIUS_LOSS_DIRS`
environment variables are the transport encoding: when the manifest binds no
plugin root (section absent or `none: true`), discovery reads them as before.
At every child spawn the declared roots are **unioned** into them, so a child
may add to the set the run declared but can never drop it.

## What happens at composition time

Custom scoreability checks are part of task identity, not just executable
helpers. A metric's `scoreability_contracts` mapping selects the classes that
decide whether an artifact may be scored. Changing a selected implementation,
its file contents, or which metric/contract uses it must change the composition
fingerprint. Primary and secondary metrics follow the same rule; relocating
the whole task package without changing its logical bindings or contents does
not change that identity. Importable `module:` bindings remain subject to the
existing pinned-environment contract rather than a recursive dependency hash.

**Compatibility correction (#425):** older framework revisions omitted custom
scoreability implementations from the fingerprint. Affected old run records
must not be re-stamped to match the corrected identity. Start a fresh workspace
and rerun; no automatic old-result migration is provided. Tasks with no custom
scoreability mapping retain their previous fingerprint through this correction.

1. The manifest is read; unknown keys refuse; required keys are checked.
2. If declared, the finite Python package is captured before plugin execution.
   Each section then resolves — files loaded, symbols imported or executed by
   path, types checked. Selected members share the captured package loader.
3. A semantic fingerprint is computed over the declared content (never absolute
   paths).
4. `bind_run_task_composition` activates every binding on one exit stack, so any
   failure unwinds all of them.
5. `verify_composition_is_bound` asserts the bindings are actually live. A
   half-composed run is fatal, not degraded.

### Custom-loss applicability and validation

A composed custom loss is executable only when `forward_contract` declares
`model_io.output`, `supervision_target`, and `custom_loss_applicability`
together. The applicability is either `equal_shape` (optionally with rank) or
an `explicit_pair` of prediction and target tensor contracts. These facts are
canonicalized into one immutable capability snapshot. Proposer, implementor,
tuner, time/VRAM measurement, and the training child consume that same
snapshot; a missing or mismatched plugin contract refuses before plugin import
or loss construction.

Tasks with semantic targets such as `[value, validity_mask]` may provide an
optional zero-argument `custom_loss_validation_pair()` on the bound task
implementation. The provider is a tiny, deterministic validation seam only:
it is bounded before plugin import, gets no physical data inputs, and does not
extend the four-method `TaskDataPath` protocol. Its absence is allowed when the
generic pair already realizes the declaration; otherwise custom generation is
unavailable with a named reason.

The supported chain/iteration launch requires an explicit task composition and
physical data directory. Do not omit the manifest expecting a scientific task
or a legacy child command to be selected automatically.

## Worked example

`configs/task_composition/quickstart.yaml` is the shipped reference manifest.
It binds only framework-owned synthetic declarations and demonstrates the same
resolution, plugin, objective, Health, and identity surfaces an external task
uses. Real scientific manifests live with their task packages outside this
repository.

---

## Next

- [Define your own task](../guides/define-a-task.md)
- [Configuration map](configuration-map.md) — which file is owned by whom
- [Composition mechanism reference](../agent-reference/mechanisms/composition.md) — for implementers

## Explicit prompt rendering providers

The optional top-level `prompt_renderer` selects exactly one installed entry
point in `siderius.prompt_renderers`. Its factory returns a
`agent.prompt_rendering.PromptRenderingProfile`. Install the trusted consumer
package into this checkout's environment before composition. No installed
provider is selected implicitly. Planner strategies remain a separate contract.

The profile declares named rendering callbacks, explicit native boundaries,
and the complete set of provider source/template files. Callbacks receive
copies of rendering inputs through the original function's keyword signature,
including defaults, and return only a string or a system/user string pair.
They cannot replace the node's validated response, saved record, or execution
decision through this interface. Installed plugins are trusted Python code;
this contract is not a sandbox.

The implementor, code validator and proposer share the native training
appendix boundary. The supported boundaries are exactly the functions decorated
with `agent.prompt_rendering.prompt_boundary` under `src/`. Each entry below gives
the boundary name, its owner function and the typed signature whose arguments a
renderer callback receives as keywords (defaults applied). Pair boundaries
(`data_analysis.*`) return a `(system, user)` tuple; every other boundary returns
one string. `tests/unit/agent/test_prompt_boundary_reference.py` requires this
list to equal the decorated functions in source, so a new, renamed or re-typed
boundary fails until this list is updated.

- `constraints.disclosure`: `src/agent/prompt_templates/constraints.py::render_constraint_disclosure(context: ConstraintContext | None) -> str`
- `data_analysis.analysis_plan`: `src/agent/prompt_templates/data_analysis.py::render_analysis_plan_prompt(analysis_input: DataAnalysisInput, discovery: DiscoverySnapshot, selected: tuple[DiscoveredAnalysisSkill, ...], interfaces: dict[str, ResolvedSkillInterface], generated_programs: tuple[tuple[GeneratedAnalysisProgram, GeneratedProgramIdentity], ...]=()) -> tuple[str, str]`
- `data_analysis.generated_program`: `src/agent/prompt_templates/data_analysis.py::render_generated_program_prompt(analysis_input: DataAnalysisInput, *, question_ids: tuple[str, ...], output_schema: dict) -> tuple[str, str]`
- `data_analysis.generated_skill_promotion`: `src/agent/prompt_templates/data_analysis.py::render_generated_skill_promotion_prompt(analysis_input: DataAnalysisInput, *, completed_programs: list[dict], output_schema: dict) -> tuple[str, str]`
- `data_analysis.report_synthesis`: `src/agent/prompt_templates/data_analysis.py::render_report_synthesis_prompt(analysis_input: DataAnalysisInput, results: tuple[SkillResult, ...], *, output_schema: dict) -> tuple[str, str]`
- `data_analysis.skill_selection`: `src/agent/prompt_templates/data_analysis.py::render_skill_selection_prompt(analysis_input: DataAnalysisInput, candidates: tuple[DiscoveredAnalysisSkill, ...], *, output_schema: dict) -> tuple[str, str]`
- `data_analysis.structured_output_repair`: `src/agent/prompt_templates/data_analysis.py::render_structured_output_repair_prompt(*, stage: str, output_schema: dict, original_output: object, validation_errors: list[dict]) -> tuple[str, str]`
- `evaluation.spec`: `src/agent/prompt_templates/evaluation.py::render_evaluation_spec(context: EvaluationPromptContext | None) -> str`
- `implementor.inherited_components`: `src/nodes/ml_model_implementor/reference_code.py::render_inherited_components_section(components: list[InheritedComponent], supplied_sources: list[str], stage: ReferenceStage) -> str`
- `implementor.reference_code`: `src/nodes/ml_model_implementor/reference_code.py::render_reference_code_section(reference_code: dict[str, str], stage: ReferenceStage) -> str`
- `implementor.repair_system`: `src/nodes/ml_model_implementor/repair_prompt.py::render_repair_system_prompt(kind: RepairKind, code_contract: str) -> str`
- `implementor.validator_feedback`: `src/nodes/ml_model_implementor/validator_feedback.py::render_validator_feedback_section(feedback: str, stage: LaterStage) -> str`
- `interpretation.model_system`: `src/agent/prompt_templates/interpretation/rendering.py::_build_per_model_system_prompt(inp: 'InterpretationInput') -> str`
- `interpretation.model_user`: `src/agent/prompt_templates/interpretation/rendering.py::_build_per_model_prompt(summary: ModelRunSummary, description: str | None, expert_advice_str: str='', human_advice: str | None=None, *, structured_health_feedback: bool=False, order: MetricOrder | None=None) -> str`
- `interpretation.score_value`: `src/agent/prompt_templates/interpretation/rendering.py::format_interpretation_score(score: float | None) -> str`
- `native_training.appendix`: `src/agent/prompt_templates/native_training.py::render_native_training_appendix() -> str`
- `proposal.failure_attempt_history`: `src/agent/prompt_templates/attempt_history.py::render_earlier_attempts(earlier: list[tuple[int, str]], final_error: str, *, heading: str, unit: str) -> str`
- `proposal.failure_cause`: `src/agent/prompt_templates/attempt_history.py::render_repair_failure_cause(cause: str, final_error: str, source_heading: str, source: str) -> str`
- `proposal.failure_entry_layout`: `src/agent/prompt_templates/proposal/previous_failures.py::render_multiline_failure_entry(number: int, entry: str) -> str`
- `proposal.template`: `src/agent/prompt_templates/proposal/__init__.py::load_prompt(filename: str) -> str`
- `proposal.time_budget_context`: `src/agent/prompt_templates/proposal/budget_context.py::render_proposer_time_budget_context(inp: ProposalInput) -> str`
- `proposer.parameter_rules`: `src/nodes/ml_model_proposal_agent/parameter_rules.py::render_proposal_parameter_rules(composition_ref: TaskCompositionRef | None, workflow_rules: ParameterRules | None) -> str`
- `tuner.execution_provenance`: `src/agent/prompt_templates/tuner/rendering.py::render_execution_provenance_block(provenance: Any) -> str`
- `tuner.training_dynamics`: `src/agent/prompt_templates/tuner/rendering.py::render_training_dynamics_line(diagnosis: Any, objective_kind: str | None=None) -> str`
- `validator.input_contract`: `src/nodes/ml_code_validator_agent/input_contract.py::render_input_contract(model_io_contract: ModelIOContract | None, segmentation_applicability: Literal['temporal', 'not_applicable'] | None=None) -> str`

An undeclared boundary raises when reached; it never silently uses another
historical profile. These boundaries are not a universal replacement for every
message produced by every node.

The `constraints.disclosure` boundary renders the
`[CURRENT RUN EXECUTION CONSTRAINTS]` block that
`agent.prompt_templates.constraints.append_constraint_disclosure` appends to
proposer, implementor, validator, interpreter, literature-review and data-analysis
user prompts, and to the tuner's planner and reflector user prompts
(`agent/llm_bridge.py`, labels `tuner.planner` and `tuner.reflector`). It is
entered on every such request, including when `context` is `None` (the block
then reports every section as missing), so a profile that covers any of those
calls, tuner calls included, must declare it or name it native.

The `evaluation.spec` boundary renders the `[TASK EVALUATION]` section appended
after the constraint disclosure. `append_evaluation_spec` enters it only while an
evaluation prompt context is bound (the manifest declares `evaluation`), so a
task without an `evaluation` section never reaches it.

The `proposal.time_budget_context` boundary renders the proposer's
`## Configured time budgets` block from `ProposalInput.trial_time_budget_minutes`
and `formal_time_budget_minutes`. It is entered on every proposer request.

The `proposer.parameter_rules` boundary renders the proposer's machine-enforced
candidate parameter rules from the task's `parameter_rules` (via
`TaskCompositionRef`) and the workflow's rules. It is entered on every proposer
request; with no rules it returns the shared generated-model-config guidance.

The `validator.input_contract` boundary renders the code validator's
`## Declared Input Contract` section from the task's `model_io_contract` and
`segmentation_applicability`. It is entered on every validator request and returns
`""` when both are undeclared.

The `implementor.reference_code` boundary renders the ancestor-source section of
the implementor's reasoning, code and repair user prompts; its `stage` argument
names the calling request. It is entered only when `reference_code` is nonempty,
so a profile that does not declare it raises only for a proposal with ancestor
source. See the [implementor contract](../../src/nodes/ml_model_implementor/ml_model_implementor.md#ancestor-reference-source).

The `implementor.inherited_components` boundary renders the proposal's declared
`inherited_components` (component, source and evidence; for experiment sources
whether the ancestor source is supplied) immediately before the ancestor-source
section of the reasoning, code and repair user prompts (#1540). It is entered only
when the proposal inherits at least one component, so a proposal that inherits
nothing never reaches it; a profile that returns `""` restores the pre-#1540
prompts. See the [implementor contract](../../src/nodes/ml_model_implementor/ml_model_implementor.md#ancestor-reference-source).

The `implementor.validator_feedback` boundary renders the validator-rejection
section of the implementor's code and repair user prompts; its `stage` argument
(`"code"` or `"repair"`) names the calling request. It is entered only when
`previous_validation_failure` is set, so first-attempt prompts never reach it; a
profile that returns `""` restores the pre-#1572 prompts. The reasoning prompt's
rejection block is rendered natively and is not part of this boundary. See the
[implementor contract](../../src/nodes/ml_model_implementor/ml_model_implementor.md#validator-rejection-feedback).

The `implementor.repair_system` boundary renders the system prompt of every
implementor repair call (`kind` is `"model"` or `"loss"`; `code_contract` is the
sibling code call's contract text). Unlike `implementor.reference_code` and
`implementor.validator_feedback`, it is entered on every repair, so a historical profile must declare it whenever a run may repair;
returning the pre-#1574 constant for each `kind` restores the old repair system
prompts. See the
[implementor contract](../../src/nodes/ml_model_implementor/ml_model_implementor.md#repair-system-prompt).

The `proposal.failure_attempt_history` boundary renders the earlier-attempt
block appended after the latest error in two kinds of text. Final failure
messages (#1538): the implementor's repair-exhaustion `ValueError` and the
native loop's per-proposal `previous_failures` entry. Retry requests (#1553):
the next implementation attempt's `previous_validation_failure` and the
proposer's comparison and causal-reasoning correction requests (and their
final `RuntimeError`). It is entered only when an earlier attempt exists, so a
single-attempt failure or first retry is byte-identical to the pre-#1538 /
pre-#1553 text; a profile that returns `""` restores that text everywhere. See
`agent/prompt_templates/attempt_history.py`.

The `proposal.failure_cause` boundary renders the cause part of the native loop's
`previous_failures` entry for an implementor that ran out of repairs
(`RepairExhaustedError`, a `ValueError`; entry `Node error: ValueError: <cause>`,
#1554). Its arguments are the exception's parts: `cause` (the headline with the
final error plus the earlier-attempt block), `final_error`, `source_heading`
(`The assembled plugin source` or `The assembled loss source`) and `source`. The
native renderer returns `cause` plus the source lines named by the final error's
SyntaxError locations, `(<unknown>, line N)` from `ast.parse` or `(<file>.py, line
N)`: at most three in-range locations in first-mention order, each with one line of
context, each line cut to 160 characters, each line printed once. Any other "line
N" text (a JSON decode error, a traceback into another module) is ignored. Lines
are counted the way Python counts them, at `\r\n`, `\r` and `\n` only. It never
includes the full source. It is entered for every repair-exhaustion entry, so a
profile covering a run that may exhaust repairs must declare it; returning
`f"{cause}\n\n{source_heading}:\n{source}"` restores the pre-#1554 entry byte for
byte. The exception's `str()` still carries the full source for logs.

The `proposal.failure_entry_layout` boundary renders one numbered item of the
legacy reasoning prompt's `## Previous Failed Proposals` block (#1555). It is
entered only for an entry that spans several lines: the native renderer writes
`  <n>. <first line>` and indents every non-blank continuation line by the width of
that prefix, leaving blank lines empty. Single-line entries are rendered natively
as `  <n>. <entry>` and never enter it. Returning `f"  {number}. {entry}"` restores
the pre-#1555 layout. The pipeline stages serialize `previous_failures` as JSON
strings and do not use it.

The `tuner.training_dynamics` boundary renders the shared diagnostic line used
by planner, reflector and interpreter. Native rendering uses shortest round-trip decimal
representations for objective endpoints, observed degradation and signed gaps. An
explicit historical provider may preserve an older textual representation;
the persisted diagnosis and metric arithmetic remain unchanged.

The `interpretation.score_value` boundary renders individual chronological
scores using the same lossless float representation. Missing scores remain
`skipped`; structured Health invalidation labels still belong to the surrounding
renderer. Historical experiment profiles may provide their original formatting.

The `tuner.execution_provenance` boundary renders the reflector's execution-provenance block.
Native rendering uses final execution `events`; an explicit historical provider
may select the separate `plan_resolution_events` checkpoint. Missing checkpoint
and an available empty checkpoint are distinct. This seam does not replace
reflector orchestration or the execution configuration. Its assembly identity
also covers the tuner planning/provenance producers, not only the renderer.

Composition pins the provider name, version, source/template and boundary-map
digest, and the framework assembly digest. They contribute to the semantic
fingerprint. Binding checks that identity; each decorated call checks source
drift. A changed profile requires a new workspace. Provider authors must include
their full implementation dependency closure in `sources` and qualify any
native boundaries against the intended framework version.

The framework assembly includes `agent/prompts.py`, the direct native owner of
the reflector SYSTEM constant and plain USER callback. Changes to this owner
invalidate rendering qualification even when the provider sources are unchanged.
This source binding does not add profile callbacks or claim a universal
transitive dependency closure; upstream codecs retain their own authority.
Qualifying a profile for reflection requires an actual bound reflector capture
with every reached native sub-boundary declared, not merely a successful bind
or an appendix-only fixture. Existing archives and old lock bytes are not rewritten.

`bind_run_task_composition` scopes rendering for composed execution.
Standalone callers may explicitly use `resolve_prompt_profile` and
`bind_prompt_profile`; they own recording and checking the expected identity.
Nested bindings restore the previous context even on failure. Omitting the
manifest field leaves native rendering and unconfigured fingerprints unchanged.

Preparation recovery is a separate declaration:
`data_analysis`'s referenced analysis-policy file may contain
`recovery_policy: {schema_version: 1, generated_program_retries: 0, plan_retries: 1}`.
These numbers are an explicit caller example, not a historical framework
default. See the [data-analysis contract](../../src/nodes/data_analysis_agent/data_analysis_agent.md#caller-selected-preparation-recovery)
for counting, deadlines, validation and identity semantics.

### Prompt-profile integrity failures

Every integrity failure of a bound profile raises one typed, run-fatal error,
`agent.prompt_rendering.PromptProfileIntegrityError` (a `RuntimeError`, not a
`ValueError`), whose message names the profile and the boundary. The failures
are: a reached boundary the profile neither renders nor marks native, provider
sources that changed during the run, a renderer that raises (the original
exception is the `__cause__`), a renderer that returns something other than the
boundary's text type, and a provider identity that differs from the one pinned
at composition. Handlers that would otherwise turn a failure into recoverable
feedback re-raise it through `raise_if_prompt_profile_failure` (#1542): the
native loop's proposal-attempt handler (no `previous_failures` entry is
written), the proposer's boldness retry, the interpreter's degraded path, the
tuner's round-failure path and the literature review's resilience boundaries.
The run stops instead of continuing with different prompts. Of these, the
proposer's boldness retry, the interpreter's degraded path, the tuner's
round-failure path and the literature review's resilience boundaries also
re-raise an execution-deadline refusal (#1590, #1603; see the candidate worker
contract). The error's
`kind` selects the remedy in its message: `undeclared` (declare the boundary in
the profile and requalify it, or run without the profile), `source_drift` and
`identity_drift` (restore or requalify the provider source), `renderer_failure`
(fix the renderer). In the candidate worker a raising node fails its body, which
already ends the loop; the node's graph evidence records
`failed`/`prompt_profile_integrity` instead of `native_failure`, including when
the error was raised in a unit child process.

## Structural preflight estimation

The optional `preflight_estimator` selects arithmetic through the installed
`siderius.preflight_estimators` entry-point group. Omission selects native
`registered-state-v1`. Installing an external provider never changes the default.
The resolved provider and framework estimation assembly enter every new semantic
fingerprint, including when the manifest omits this section.

```yaml
preflight_estimator: my-qualified-estimator-v1
```

This name is an example; the user must install the package that declares it in
both the launcher and worker environments. Missing, duplicate, changed or
unqualified providers fail before the worker constructs a model or loads task
probe data. The provider owns arithmetic only. The framework retains sampling,
candidate batches, resource caps, intensity checks, admission and failure domains.
See [the estimation contract](preflight-estimation.md) for source qualification,
input/output schemas, known estimation limits and migration boundaries.

### Inference refusal verification

The independent `inference_preflight` declaration chooses how to handle an
inference VRAM estimate that refuses after training checks passed:

```yaml
inference_preflight:
  mode: bounded_measurement
  max_batches: 3
```

These are the resolved native defaults. The adapter measures at most this many
real evaluation batches at the final refused batch size, in one isolated worker.
It does not search for another batch or override training, compute-intensity,
schema or missing-evidence failures. The worker spends the remaining preflight
time and uses the same host-memory and VRAM limits. Empty or absent evaluation
data, changed source/device identity, incomplete telemetry or cleanup failures
cannot clear the refusal. A dataset constructor may read beyond the selected
batches; the existing process memory and time limits still bound that work.

`mode: static_only` explicitly preserves structural refusal without the extra
worker. Historical experiment packages own selecting this mode together with
their qualified estimation/rendering plugins. Installing a plugin alone never
selects this policy. Both fields enter task identity, so changing either needs a
new workspace; archived records remain unchanged. The standalone native adapter
uses the same default unless the caller explicitly binds a policy.

The separate `memory.inference_verification` record describes the observed
evaluation coverage, request/source/device identity and resulting decision.
The original static evidence remains a refused estimate even when bounded
verification permits execution. Raw driver samples and the journal are stored
under the workspace's `preflight_workers/inference_verification/` directory.
An admitted sample does not certify every later input, trained weight or
non-allocator transient; normal execution safeguards remain necessary.

### Candidate validation fixture contract

A task implementing `model_validation_input(request)` may also declare
`model_validation_contract`, as a `ModelProbeContract` instance or an equivalent
mapping validated at the task-object boundary. It contains:

- `description`: nonempty semantics of the synthetic CPU fixture, including what
  a candidate must accept. The implementor receives this declaration during
  reasoning, code generation and repair.
- `symbolic_extent_config_field`: optional candidate configuration field holding
  a positive integer extent. It requires exactly one shared non-batch symbolic
  dimension across the input/output contract and no dynamic axes. Fixed axes
  remain unchanged. A conflicting candidate temporal extent is rejected.
- `config_fields`: explicit names of candidate scalar configuration fields made
  available as `ModelProbeRequest.candidate_config`. Include the extent field
  here if the fixture needs to read it directly; the resolved `input_shape`
  already incorporates it. Undeclared configuration is not exposed.
- `max_input_elements`: required positive integer upper bound on the product of
  the resolved input shape, checked before fixture allocation. This bounds the
  check, not the production dataset or model memory.

The candidate configuration and model parameter count are never reduced for a
fixture. Missing or invalid candidate fields are candidate construction errors
that can be repaired. Malformed task declarations, ambiguous dimension bindings,
identity mismatches and fixture allocation-cap violations are setup errors;
retrying candidate code cannot resolve them. Declared checks append their actual
input/output geometry and exposed candidate fields to forward-failure feedback.

Without a declaration, existing fixture geometry, prompt text and failure text
remain unchanged. A declaration without an extent binding uses the existing
shape recipe (including candidate temporal lengths where supported); its prompt
shows the recipe's default input shapes. Symbolic alignment alone is not a
promise that arbitrary sizes are scientifically valid. Tasks must declare a
fixture that their supported candidate models can legitimately consume.

Declared candidate checks execute generated model code in the existing bounded
probe child, including implementor forward-only checks and generated validator
tests. The input cap is not an activation-memory guarantee. Child failure or
resource exhaustion rejects the candidate rather than granting a pass; task
setup failures retain their separate typed transport.

## Structured evaluation declarations (composition and inspection)

Keep evaluation declarations concise: at most 32 components and 64 constraints.
Each component meaning and rubric-balance guidance allows 1000 characters;
metric units allow 128 characters. These limits bound authored declarations,
not the scientific values being measured. Invalid fields are named in composition
errors. Agent prompts delimit the declaration block and indent multiline prose.

The optional `evaluation` section declares candidate selection separately from
training `objective`. It composes, validates and renders for agents. Primary-only metric selection
and weighted-sum formula selection on the native task-owned scoring route can launch;
builtin measurement components and feasibility constraints on the same route can
launch; rubric components and rubric balancing launch as agent guidance. An absent section adds no semantic payload key or prompt
bytes. Full fingerprints can still change with the release's estimation assembly.

```yaml
evaluation:
  components:
    - kind: metric
      id: accuracy
      metric: accuracy             # already declared primary or secondary id
      meaning: Fraction of correct predictions on the evaluation split.
      units: fraction
      range: {lower: 0.0, upper: 1.0}  # descriptive only
  selection:
    kind: formula
    formula:
      family: weighted_sum
      params:
        terms:
          - component: accuracy
            weight: 1.0
            lower: 0.0
            upper: 1.0
            out_of_range: refuse  # required; alternatively clip
```

This example launches on the native task-owned scoring route. Adding a
`constraints:` entry (for example
`- {component: accuracy, op: '>=', threshold: 0.95}`) still composes and
inspects, but requires the closed `feasibility constraints` capability, so the
run is refused at launch.

Metric references use post-transform scalar units and inherit direction from
MetricSpec. Weighted_sum declares its normalization on each term and emits
higher-is-better utility. Constraints use raw component values; a Trial or Formal
candidate that violates one, or lacks a finite value for one, is not scoreable
(`requirement: constraint:<component>`) and is therefore never selected. Rubric components
and `selection: {kind: rubric_balance, rubric: {id, version}, guidance: ...,
deterministic_ranking: {kind: primary}}` resolve task-declared rubrics; their actual
SHA is pinned even when the authored reference omits it. No rubric enters arithmetic.
Both launch as rendered agent guidance; ranking uses `deterministic_ranking`.

`compose_run_task_bindings(path).evaluation.inspect()` returns composition warnings,
term marginal utility rates and required runtime capabilities without executing a
candidate. Custom `component_kinds` load a file-backed registration through the
existing symbol loader. Builtin `kind: measurement` components measure the trained
checkpoint once per candidate in the scoring child: `trainable_parameter_count`,
`total_parameter_count`, `model_bytes`, or `inference_latency_ms` (median of timed
forwards on a declared `protocol.input_shape`). Each declares an explicit
`direction`; a failed measurement that a formula term needs makes the candidate not
scoreable. Exact models, defaults, registry interfaces,
identity and downstream Health/threshold boundaries are owned by the
[evaluation contract](../../src/execute_tools/evaluation-contract.md).
The task-author walkthrough, with worked utility arithmetic and the inspection
script, is [declare how your task judges candidates](../guides/evaluation/README.md).
