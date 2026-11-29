# Settings page contract

This contract owns the authenticated server-side Settings page, its routes and
its browser controls. Shared configuration and precedence remain under
[Global settings](console-contract.md#global-settings); the console also owns the
[HTTP boundary](console-contract.md#http-boundary) and
[session and routing](console-contract.md#persistent-views-routing-and-session).
The header's browser-local display switches have a separate
[layout owner](console-contract.md#layout-system-settings-and-onboarding).
Export reads [saved workflow source](editor-contract.md), not an unsaved draft;
[Task summaries](task-page-contract.md#task-summary-read-only-task-panel) remain read-only.

### Settings page and routes

Owners: `settings_service.ConsoleSettings` (view, CAS write, folder listing),
`settings_routes.settings_router`, `settings_views` (payloads), `static/settings.js`
(`#settings` route). `create_app(config, settings=None)` takes the startup
`SettingsContext` (`__main__` passes `load_console(...).settings`, which records
`console_path`); without it the page reports `enabled=false` and refuses writes.
All routes sit behind `RequestBoundary` (bearer token, exact Origin on mutation,
JSON ≤256 KiB). Refusals are `{"error": {code, message}}` and never echo input.

| Route | Effect | Refusals |
| --- | --- | --- |
| `GET /api/settings` | `SettingsView`: `enabled`, `writable`, `settings_sha256` (file on disk), `pending`, `active` + `active_sha256` (startup snapshot), `restart_required = settings_sha256 != active_sha256`, `rows`, choice cards (allowlist IDs and library files whose bytes match their name), `data_roots` (ID/label), `tasks` (with the `data_root` origin), `workspace_root`, `WorkspaceReadiness`, `host` | — |
| `PUT /api/settings` | `SettingsWrite{expected_sha256, settings}`; under its thread lock and `files.private_file_lock(global_settings.json)`: re-read the file no-follow and compare sha256 (absent matches only `null`), resolve console.json with the candidate settings, run `validate_resolved`, then publishes 0600 through the parent opened with `files.open_directory` (temp file `O_EXCL\|O_NOFOLLOW`, complete write via `files.write_all`, fsync, `os.replace` with `src_dir_fd`/`dst_dir_fd`, design §5.1; on any failure before the replace the temp file is removed and the previous file is untouched; a failed removal is added as a note to the original error and the 422 says a temporary file may remain). If the directory fsync after a successful replace fails, the save stands: 200 with the new `settings_sha256` and `SettingsView.notice` saying durability is not confirmed; returns the new view. A readable but invalid file keeps its digest, so a Save may replace it under the same CAS | 403 `read_only` (no policy, `browser_writable=false`, or no context); 409 `stale`; 422 `settings_unreadable` (not a private 0600 regular file; names the fix); 422 `settings_invalid` with the `SettingsInvalid` predicate, a generic validation message, or an unavailable/linked settings folder |
| `POST /api/settings/library` | `LibraryUpload{kind: "llm"\|"advice", label (1..63), content}`; content bytes are validated first (`parse_llm_config_bytes` → 422 `invalid_file` "Not an LLM profile: …"; `parse_advice_bytes(label="upload")` → 422 with the owner's message), then published with `publish_bytes_write_once` (0600) to `library/<kind>/<slug>-<sha12>.json` after `canonical(dir)`; `slug` lowercases the label to `[a-z0-9-]`, ≤50; returns `LibraryRef` | 403 `read_only`; 422 `invalid_file` or empty slug; 409 `exists` when that name holds different bytes (identical bytes return the existing ref); 409 `unavailable` without a library directory |
| `POST /api/settings/exports` | `ExportRequest{project_id, task_id, name (Id), expected_source_sha256}` (`settings_export.py`): reads the project's saved source with `WorkflowAuthoring.read` and requires its sha256 to equal the request; creates `exported_configs` (0700, ownership-checked via `workspace.ensure_owned_directory`) and `mkdir(name, 0700, dir_fd)` exclusively; writes `workflow.py` (source bytes), `llm.json` (`config_bytes(task.llm_config_file)`) and, only when non-empty, `advice.json`, each `O_CREAT\|O_EXCL\|O_NOFOLLOW` 0600 relative to that descriptor. `advice.json` maps `preparation_options.proposal_advice`/`implementation_advice`/`validation_advice` → `propose`/`implement`/`validate` and `training_settings.launch.human_advice_tune` → `tune`, omits empty values, and is validated with `parse_advice_bytes` before writing; returns `ExportResult{name, files}` | 403 `read_only` (same opt-in as PUT); 404 unknown project/task; 409 `stale`, `unavailable`, or `exists` with a free-name suggestion that is itself a valid ≤80-character name (an interrupted export's directory stays taken; nothing is deleted); 422 `invalid_workflow` (saved source does not parse, so advice cannot be read), `invalid_profile` (`parse_llm_config_bytes` refuses the task profile, as `--llm_config` would) or `invalid_advice`. Any other `OSError` while writing files is the generic 500; the partly written directory stays and its name stays taken |
| `GET /api/settings/exports/{name}/{file}` | `file` ∈ `workflow.py`/`llm.json`/`advice.json`; opened `O_NOFOLLOW` beneath `files.open_directory(exported_configs/<name>)`, regular file ≤1 MiB; `application/octet-stream` attachment. The browser fetches it through `consoleSession.download` (bearer header) and saves a Blob | 404; 422 unknown file name |
| `GET /api/settings/folders?root_id=&subpath=&limit=` | `FolderListing{entries, incomplete}`: direct children of an allowlisted root, walked with `files.open_directory` then `O_DIRECTORY\|O_NOFOLLOW` per segment and `os.scandir(fd)`; directories as `directory`, symlinks as `link`, files omitted; sorted; at most `limit` (1..200) of at most 4096 examined; `incomplete` when more exist | 404 unknown root or unavailable/linked folder; 422 subpath syntax (`check_subpath`) or limit |

Cards (`settings_library.py`): `ProfileCard{label, ref, routes, required_names,
problem}` projects routes with `setup_review.routes.node_llm_routes` over every
role and names with `candidate_worker.preflight.credential_requirements` (names
only); `AdviceCard{label, ref, present_keys, unsupported_keys, problem}` reads with
`safe_bytes` + `parse_advice_bytes` and marks `interpret`/`analysis`/`mindset`
(no reusable carrier yet). Library cards list only regular files whose bytes hash
to their name; an unreadable allowlisted file shows `problem` instead of failing
the view.

Export reads the startup snapshot's configuration (the executable values), never
settings saved but pending a restart.

Not in this release: editor-inspector origin chips and the reviewed "Use global
data folder / advice file in this workflow" edits (they need GUI batch 2), and a
workflow `advice_path` reference (PR-6b). The new-run review appends, client-side
from `GET /api/settings` rows, the origin of the resolved `llm_config_file` and
`data_root` (`consoleSettings.originLines`); origins stay presentation only.

`SettingsView.problem` names an unusable settings file on disk and its recovery
(chmod 600, fix/restore, or Save over a readable invalid file); `pending` is then
`null` and the view still returns 200. Cooperative file writers use
`files.private_file_lock(path)`: exclusive `flock` on `.<filename>.lock` beside
the target, held from the final re-read/comparison through atomic replacement.
The lock is a stable owned regular inode, mode 0600, one link, opened through
no-follow directory descriptors. It is never replaced or unlinked; descriptor
close releases it, including on exceptions/process exit. The existing thread
locks still protect in-memory state. This protocol covers global settings,
experiment setups and add-task's console.json writes. A waiting stale writer
re-reads after acquisition and refuses instead of overwriting the winner.
Manual editors or external writers that do not take this lock are outside its
exclusion guarantee; stop concurrent writers before editing those files.

`configuration_lock` owns lock-contention admission: a fixed 1.0-second console
responsiveness budget, independent of machine capacity. Settings writes and
setup creation create one absolute monotonic expiry before taking their
in-process lock, then pass that same expiry to `private_file_lock`; the file
wait does not receive a fresh budget. Thread acquisition uses its remaining
timeout; file acquisition polls `LOCK_EX | LOCK_NB` with waits of at most
0.02 seconds and no longer than the remaining budget. Each acquisition permits
an immediate nonblocking attempt, including when no waiting budget remains.
Scheduling can delay a return; this is a bound on requested contention waits,
not a hard wall-clock completion deadline. No limit is imposed on filesystem
open/metadata calls or on rendering, validation, reads, fsync and publication
after admission. An admitted transaction is not cancelled partway through.

Contention exhaustion raises typed `ConfigurationBusy` (`OperationFailure` code
`configuration_busy`). Settings and setup HTTP writes return 409 with a fixed
path-free retry message, rather than reporting invalid input or an unsafe
folder. Setup entry reads and Settings library upload also bound their shared
thread-lock waits; entry-read consumers use the same global 409 projection.
`publish_task` projects busy into `AddTaskBusy`, a subtype of the existing
`AddTaskRefused`; the add-task CLI retains exit 2 and prints retry guidance.
This preserves existing valid request/configuration formats; no wait flag or
browser-supplied policy is added.

Setup creation acquires both locks before materializing its project directory;
it retains the initial and final fresh CAS checks and the existing admitted
validation/failure behavior. A busy writer does not publish target configuration
or registry bytes; a busy setup request creates no project directory. First
creation of the stable sibling `.lock` is an allowed coordination side effect,
and it remains in place after refusal. Add-task `--from-bundle` may already have
copied its package before configuration publication; the existing CLI notice
continues to identify that unregistered package left in place. Release followed
by retry still requires a fresh CAS snapshot; busy is never permission to
overwrite a predecessor's completed change. Regression owners are
`test_configuration_lock_wait.py` (actual file/thread holders, cumulative budget,
typed projections and no-write/retry) and `test_configuration_cas.py` (fresh CAS,
cross-process exclusion and private/no-follow stable lock validation).
The folder listing reports `409 root_changed` when an allowlisted root is no longer
canonical (it now contains a link or moved).

`SettingRow{name, task_id, origin, label, effective}` covers `advice` (global) and,
per task, `llm_profile`, `data_root`, `preparation_root`, `candidate_root`,
`reusable_runs_root`; `origin` adds `not_set` for an unselected advice file; a
settings-selected data folder is labelled `<root label> / <subpath>` from the active
`FolderRef`; `effective` is the resolved server path of the running
snapshot. Origins are presentation only. A saved file applies after restart
(OQ-2): routers keep the startup snapshot. Stale safety (P4): after a profile
change and restart, a configured-task preparation made with the old profile no
longer matches exactly one task (`resolve_prepared_context` → `task_policy`), and
a reusable capture fails `check_request_policy`. `session.request(path, body,
method)` is the single bearer owner for `PUT`.
