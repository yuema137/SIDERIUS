# Read-only Task page contract

This contract owns the Task summary API and its browser panel. The console owns
shared [HTTP boundaries](console-contract.md#http-boundary) and
[session, selection and routing](console-contract.md#persistent-views-routing-and-session).
The [task composition reference](../../../docs/reference/task-composition.md)
describes the package declarations reported here; their source owners remain authoritative.

## Task summary (read-only Task panel)

Owners: `task_summary.py` (`TaskSummaries`, `TaskSummaryView`, `walk_data_root`),
`task_summary_routes.py`; package facts come from the sandboxed composition child
(`tools/setup_review/package_facts.py`). Task code never runs in the console process.

Routes (authenticated, `RequestBoundary`):

- `GET /api/tasks` -> `{tasks: [{task_id, label, revision}]}` from configured `TaskChoice`s
  (`revision` is `task_revision.revision` or `null`).
  Experiment-setup counts are omitted until a setup registry exists.
- `GET /api/tasks/{task_id}/summary[?refresh=1][&count_samples=1]` ->
  `TaskSummaryView` (`schema_version: siderius.console-task-summary/v1`); 404 for an
  unknown task. Prerequisite and observation failures are states, never HTTP 500.

States: `observing` (child running; poll the same URL), `ready`, `failed`
(`failure: {stage, message}`; `stage` is a `CheckFailure` stage such as
`composition`, `planner_strategy`, `package_facts`, `sandbox`, `transport`,
`stale_manifest`, or `console` for an unexpected console-side error) and
`unavailable` (`unavailable: {reason, hint}`; `reason` is `sandbox_missing`,
`data_root_missing`, `manifest_missing` or `llm_config_unreadable`). The model
profile is read because the child resolves its planner strategy exactly as the
editor's task observation does. Console-side exceptions and package scope/storage/sample-count exceptions use
`tools.setup_review.summary_errors.summary_error_message`: fixed, bounded filesystem,
invalid-value or unexpected-error categories. Raw exception text and task-defined
exception class names are never included by this owner.

Observation: the request thread reads the manifest digest and model profile, then
builds `CompositionJob(summary=TaskSummaryRequest(data_root, count_samples))` with
the task's `preparation_timeout_seconds`. A background thread walks `data_root`
and runs `observe_composition` under `preparation_root/<uuid4>` with the task's
`task_read_only` sources; `data_root` is mounted read-only only for summary jobs.
`SandboxUnavailable` from the sandbox owner maps to `unavailable/sandbox_missing`.
Cache: in memory, keyed by `(task_id, manifest sha256, digest of the job with an
empty scratch)`; a changed manifest yields a new key and drops that task's old
entries; `refresh=1` re-observes unless an observation is in flight. Sample counts
are a separate key and run only when `count_samples=1` is requested.
Only the manifest bytes enter the key: after editing any other package file
(plugins, declarations, Health config, task code) the operator must Refresh
(`refresh=1`) to see the change.

View fields:

- `data_root`, `run_policy` (`TaskChoice` timeouts, network, devices,
  `candidate_environment_names` as names only, `allowed_output_types`). No credential
  file is read; no secret value can appear.
- `data_volume`: `{files, bytes, complete, entry_cap, incomplete_reason}` from a no-follow walk
  (`os.scandir`, symlinks counted as entries and never followed), capped at
  100 000 entries and a five-second monotonic wall-time budget. Entries on a
  different `st_dev` from the data root are skipped (including mounted
  subdirectories). Entry/time caps, skipped devices and filesystem errors yield
  `complete=false` with partial totals. `incomplete_reason` is `null` for complete
  totals; otherwise `entry_cap`, `time_budget`, `other_device` or `unreadable`
  (including vanished entries). A stopping cap/time budget takes precedence over
  skipped-entry reasons; otherwise the first skip reason is retained. The Task tab
  renders the reported reason and labels both totals as lower bounds.
  An entry error skips only that entry; directory open/iteration errors skip the
  remaining directory. The deadline is checked before visiting more entries or
  directories, so completing the final entry after the deadline remains complete.
  It cannot interrupt an already-blocked kernel call.
- `package` (only when `ready`): `identity` (`semantic_fingerprint`,
  `task_data_path_id`, configured `task_revision`, `revision_matches`),
  `description` and `model_io` (the composed `task_description` and
  `forward_contract`), `partition_count`, `main_score` (primary metric `id`,
  `direction`, `aggregation` from the metric declaration),
  `observational_metrics` (secondary metrics), `locked_parameters`
  (`ParameterRules` path -> its single serialized kind `exact`/`range`/`allowed`/`predicate` and value; `{"exact": null}` is a lock of null),
  `objective` (`LossConfig` dump) with `objective_source` `task` or
  `planner_chooses`, `deliverable` (`DeliverableNaming` dump or `null` when not
  declared), `health` (`project_health_roster`: `declaration` and per gate
  `gate_id`, `checks`, declared `role` `blocking`/`observational`), `plugins`
  (`configured_ref`, `symbol`, `roles`), `model_types`, `scopes`, `sample_counts`.
- Plugin `roles` come only from exact file identity: the source files of the
  resolved task data path and metric implementations, the model-plugin binding's
  plugin paths, and `source_paths` keys whose value equals the plugin path;
  otherwise `["unrecorded"]`. Names are never interpreted.
- `scopes` (`DataScopeFacts`): the task's full declared split, before any
  run-level sampling: built by `task_data_path.build_full_declared_split` (`formal`,
  `snapshot`, portion 1.0, a declared frozen training pool's parent pool), no sampling
  seed and no planner task parameters (`basis` states this). A run's own portions and seeds
  select a subset of it. `declared` carries per-leg
  `{file_count, expected_on_disk_bytes}` from the task's `storage_read_scope`;
  `not_declared` (no scope capability or no `storage_read_scope`) carries no
  volumes, never 0; `failed` carries the task's message. There is no test-split
  concept: only training and evaluation scopes are shown.
- `sample_counts` (`SampleCountFacts`, only with `count_samples=1`): `len()` of the
  task's `training_dataset` (`train_portion=1.0`) and
  `validation_dataset` over those scopes; `not_countable` when the task builds no
  scopes or its datasets have no length. Counting may read the data; it runs in the
  same sandbox and timeout.

### Task panel (browser)

`task-tab.js` renders the selected task's `TaskSummaryView` into `#task-panel-body`
(presentation only; every server string is written with `textContent`). It requests
`tasks/<id>/summary` when the Task view is shown with a selected task and polls the
plain URL every second while `state` is `observing` (only while the Task view is
shown). `#task-summary-state[data-state]` carries the state: `observing` says the
package is being read; `failed` shows the stage and message and asks for a fix and
Refresh; `unavailable` shows a sentence for the `reason` and the server `hint`.
Console facts (identity, data folder and volume, run policy) render in every state;
package sections render only when `ready`. Section ids in order: `#task-identity`
(label, task id, `package_id · revision` or unversioned, a warning when
`revision_matches` is false, description, collapsed fingerprint/data path),
`#task-data` (data folder, files, decimal KB/MB/GB size with exact bytes in the title,
"(at least)" when `complete` is false, partitions, training/evaluation split
`file_count · expected_on_disk_bytes` or "not declared by this task", the `basis`
sentence, `#task-count-samples` → `?count_samples=1`, polled until not observing,
result in `#task-sample-counts`), `#task-model-io` (non-empty `forward_contract`
fields), `#task-objective` (non-null `LossConfig` fields, or "the planner chooses"),
`#task-main-score` (metric id, `higher`/`lower` shown as "Higher/Lower is better",
aggregation; `#task-observational-metrics` labels secondary metrics **Recording**),
`#task-health` (`#task-health-gates`: gate, checks, Blocking/Recording/Undeclared from
the declared `role`; "This task declares no Health checks" for zero gates),
`#task-plugins` (`#task-plugin-table`: configured ref, symbol, roles; model types),
`#task-locked` (`#task-locked-table`: path, rule, JSON value), `#task-deliverable`
and `#task-run-policy` (timeouts, network, devices, GPU: the passed GPU device
nodes (`/dev/nvidia<N>` or `/dev/dxg`) or the shared #1148 sentence "This task does not pass a GPU into the run sandbox;
runs that train a model will be refused." from `compute-requirement.js`, credential names, allowed output types). `#task-refresh`
requests `?refresh=1` and is disabled while observing. `GET /api/tasks` items carry
`revision` (the configured `task_revision.revision`, `null` when unversioned).

`CompositionJob.summary` and `CompositionResult.package` are excluded when absent,
so existing check/editor job digests and observations are byte-identical. The
transport refuses a passed result whose `package`/`sample_counts` presence does not
match the request.
