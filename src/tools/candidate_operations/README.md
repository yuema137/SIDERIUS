# Launch and follow runs in the background

`python -m tools.candidate_operations` starts a prepared run as a background
*operation*, returns at once with an operation ID, and lets you read its status
and logs, stop it, or pause and resume a research loop later, even after you
close the terminal. If you followed
[getting started](../../../docs/getting-started/README.md#write-and-run-a-workflow-declaration),
start at [Run a prepared reusable workflow](#run-a-prepared-reusable-workflow).
The same tool also submits other [preparation](../candidate_prepare/README.md)
and [candidate](../candidate_worker/README.md) requests
([Submit other request kinds](#submit-other-request-kinds)). Preparation and
candidate execution remain separate choices. Candidate execution can call
providers and execute generated code.

Use Linux, bubblewrap and this checkout's synced `.venv/bin/python`. Keep the
operation in a persistent user session or service: detaching a process does not
protect it from host reboot or a session manager that kills all processes on
logout. Follow the [credential binding instructions](../../../docs/getting-started/installation.md#api-keys)
before candidate execution.

## Run a prepared reusable workflow

First [prepare your reusable workflow](../candidate_prepare/README.md#prepare-several-runs-from-one-workflow).
Each prepared run has its own directory with captured source, inputs and a future
workspace. You can launch that capture even after editing your source for future
runs. The operation checks that the selected capture and native inputs still agree.

1. Save `store.json`. Include your runs directory in both `preparation_roots`
   and `candidate_roots`: the prepared inputs and future workspace are siblings
   inside each run directory. `state_root` is where the tool keeps its own
   records: a separate, absent directory whose parent already exists. Use
   canonical absolute paths:

   ```json
   {
     "state_root": "/absolute/operations",
     "preparation_roots": ["/absolute/runs"],
     "candidate_roots": ["/absolute/runs"]
   }
   ```

   Native output paths must be descendants of their configured roots. State
   must be separate from inputs, outputs and framework code. New state is private;
   existing state directories must belong to you and have mode `0700`.
2. Use `select_reusable_preparation` and `build_reusable_operation`, following the
   [Python construction recipe](candidate-operations-contract.md#shared-python-and-cli-recipe),
   to select the reported prepared directory and save `reusable-submission.json`
   outside it. Your coding assistant or integration can do this immediately after
   preparation. Review the selected task, workspace, nodes, provider routes and
   execution limits. These describe the captured workflow; current source edits
   belong to later runs.
3. Bind the chosen credentials and submit:

   ```sh
   .venv/bin/python -m tools.candidate_operations submit \
     --store-config store.json --request reusable-submission.json
   ```

   Save the returned `operation_id`. Exit zero means the request was admitted
   or already exists; it does not mean the run succeeded. If the workflow trains
   but the request lists no GPU device, `submit` also prints a `Warning` on
   stderr: the run is still admitted, but it will be refused when it reaches
   training, so prepare a new request on the machine with the GPU.

Follow it with the [status and log commands](#read-status-and-logs) below. If the
response is lost, resubmit the saved file unchanged: the same operation is
returned without a second execution, even if preparation files later disappear.
Changed preparation files refuse a new launch. Preserve run artifacts so status
readers can continue to verify the native result.

`prepared` means inputs exist; `starting` means an operation was admitted. A later
native `accepted` means candidate validation passed and proposal, implementation
and validation outputs are available. It does not mean training or scientific
scoring ran. Professional and Assistant work use this same Python/CLI route; the
browser console offers the same launch through its prepared-run selector. To
continue a paused research loop, see
[Stop, pause or resume a research loop](#stop-pause-or-resume-a-research-loop);
failed, stopped or finished runs cannot be resumed.

## Read status and logs

Reopen the result and read a bounded log chunk:

```sh
.venv/bin/python -m tools.candidate_operations status \
  --store-config store.json --operation-id OPERATION_UUID
.venv/bin/python -m tools.candidate_operations log \
  --store-config store.json --operation-id OPERATION_UUID \
  --kind native --offset 0 --limit 65536
```

`status` reports the operation's `state`:

| `state` | Meaning | What to do |
| --- | --- | --- |
| `queued` | Waiting for room in a [shared host ledger](#share-one-gpu-budget-across-operations) | Wait, or [`cancel`](#stop-a-running-candidate-now) |
| `active` | Its process was observed running | Follow `log` |
| `completed` | A validated native receipt exists; read `receipt.status` below | See the next table |
| `operation_failed` | The operation did not reach a native receipt (for example `cancelled_while_queued`) | Read `log --kind operation` |
| `unknown` | Evidence is insufficient; it blocks new submissions to this store and is never retried automatically | Investigate; preserve the records |

When `state` is `completed`, `receipt.status` says what the native step reported:

| `receipt.status` | Meaning |
| --- | --- |
| `prepared` | Preparation captured the inputs; nothing ran |
| `accepted` / `rejected` | Candidate validation passed / failed; no training implied |
| `completed` | Train & tune returned; read scores and Health before trusting results |
| `paused` / `stopped` | A research loop paused (review before resuming) or stopped (final) |
| `cancelled` | Stopped at once by `cancel` |
| `failed` / `timed_out` / `interrupted` | The native step did not finish; read the native log |

A finished run is not a scientific verdict: read its scores and Health results
before you compare it with other runs.

Only one operation may occupy a store. A new operation cannot reuse an older
operation's receipt at the same output path. A completed operation also keeps
its slot until its process is observed exited. A store does not queue
submissions: a second submission to a busy store is refused with `busy`. (A
shared host ledger queues runs across stores; see
[Share one GPU budget across operations](#share-one-gpu-budget-across-operations).)
To stop a running candidate, see
[Stop a running candidate now](#stop-a-running-candidate-now). Captured native
continuation is limited to the explicit route below.

Keep status readers and the console in the same container/PID namespace that
launched the operation. Containers can give the same process different PID
numbers, so a reader in another namespace cannot safely decide that it ended.
That uncertainty blocks release of its slot and End of an abandoned loop.
Older records without namespace information retain the previous same-namespace
assumption, so they can still release capacity after an upgrade. They cannot
detect readers in another namespace. New records whose namespace cannot be
read stay unknown and cannot release capacity; see the
[observation boundaries](candidate-operations-contract.md#host-reservation-ledger)
for the compatibility rule.

Use `--kind operation` for wrapper output. Logs and full native receipts are
trusted local data and may contain sensitive task or plugin output. Byte cursors
advance using `next_offset`; chunks can split UTF-8 characters. An offset beyond
the current file size reports truncation and restarts at zero. Same-size log
replacement cannot be detected by this cursor. The
[technical contract](candidate-operations-contract.md) defines integrity checks,
credential limits and deployment boundaries.

For reported LLM tokens, Python callers can use the same stored operation UUID:

```python
from pathlib import Path
from uuid import UUID
from tools.candidate_operations import OperationStoreConfig, read_operation_tokens

config = OperationStoreConfig.model_validate_json(Path("store.json").read_bytes())
snapshot = read_operation_tokens(config, UUID("YOUR_OPERATION_UUID"))
print(snapshot.model_dump_json(indent=2))
```

Replace the UUID with your submitted operation ID. Candidate results group the
observed provider reports by requested and served model; preparation returns
not applicable. Missing fields remain null, partial reads are labeled and repeated
reads replace the snapshot. Missing or unrecorded usage may exist; these sums do
not establish complete billing. You can also paste a code-submitted operation ID
into the [local console](../candidate_console/README.md) to see the table, status
and logs. No matching console task choice is needed for known-ID monitoring;
use the same admitted operation store configuration.

## Submit other request kinds

Use these steps for an existing [preparation request](../candidate_prepare/README.md)
or [candidate request](../candidate_worker/README.md) rather than a prepared
reusable workflow.

1. Create separate external directories for prepared bundles and candidate
   workspaces. Save `store.json` with their canonical absolute paths and an
   absent state directory whose parent already exists:

   ```json
   {
     "state_root": "/absolute/external/operations",
     "preparation_roots": ["/absolute/external/bundles"],
     "candidate_roots": ["/absolute/external/runs"]
   }
   ```

   The root and state rules of
   [step 1 above](#run-a-prepared-reusable-workflow) apply.

2. Wrap your existing native request JSON in a submission. Choose `prepare`, `prepare_reusable` or
   `candidate` explicitly. This example reads `native-request.json` and writes
   `submission.json`:

   ```sh
   .venv/bin/python - <<'PY'
   import json
   from pathlib import Path
   from uuid import uuid4
   envelope = {
       "kind": "prepare",
       "request_id": str(uuid4()),
       "request": json.loads(Path("native-request.json").read_text()),
   }
   Path("submission.json").write_text(json.dumps(envelope))
   PY
   .venv/bin/python -m tools.candidate_operations submit \
     --store-config store.json --request submission.json
   ```

   Save the returned `operation_id`. Exit zero means the request was admitted
   or already exists; inspect its status to learn the native outcome. Resubmitting
   identical JSON with the same ID returns the same operation without running it
   again. Different content with that ID is refused.

   Every run uses one random seed. Without `--run-seed N`, SIDERIUS picks one
   and records it; `status` shows it as `run_seed`. Add `--run-seed N` (an
   integer from 0 to 2^53 - 1) to choose it yourself, and repeat the same value
   whenever you resubmit that file.

3. Reopen the result with the [status and log commands](#read-status-and-logs).
   For preparation and candidate kinds, `completed` means a validated native receipt exists. Read `receipt.status`:
   preparation can be `prepared`, while a candidate can be `accepted` or
   `rejected`; both can fail, time out or be interrupted. Acceptance means native
   candidate validation passed, not training or scientific scoring. A direct
   [four-stage candidate request](../candidate_worker/README.md#add-native-training)
   can instead return native `completed`: the tuner returned, which does not
   establish scientific validity. Read its native output for scores and Health
   results. To execute a
   legacy prepared bundle, review its `candidate_request_path`, wrap that file with
   `kind: "candidate"` and a new UUID, then submit explicitly.

## Prepare a reusable workflow in the background

Create a [reusable preparation request](../candidate_prepare/README.md#prepare-several-runs-from-one-workflow)
from your saved workflow. Include its runs directory in both root lists in
`store.json`; each run contains sibling `inputs/` and `workspace/` directories.
Keep operation state separate. Wrap the request as shown above, using
`"kind": "prepare_reusable"` and a fresh operation UUID, then save and submit it.
The command returns after dispatch. Preparation captures saved source and runs
trusted task composition offline; it does not launch a candidate or need provider
credentials.

Use the same status and log commands. Success is `state: "completed"` with
`receipt.status: "prepared"`; `receipt.envelope` identifies the capture to review
in the steps below or in the console's existing prepared-run selector. Failed,
timed-out and interrupted preparations can also be `completed`, so check the
native status. Missing or contradictory evidence is `unknown`.

Retain the original submission for recovery. Resubmitting it with the same UUID
returns the admitted operation even if source/configuration files disappear; it
does not prepare again. New preparations need fresh operation and run UUIDs.
Python integrations can bind a reviewed set of source/configuration bytes using
the [typed expectation and recovery API](candidate-operations-contract.md#detached-reusable-preparation).
Create the preparation request through Python or the CLI; the console can monitor
this operation UUID.

## Share one GPU budget across operations

Each store runs one operation at a time, so running several candidates at once
means using several stores. On their own, separate stores do not know about each
other: two of them could start training on the same GPU and exceed its memory. A
shared host ledger fixes that. You declare the host budget once. Every candidate
submitted with that ledger reserves part of the budget before it starts, and gives
the reservation back when its processes, including training, have ended.

1. Create the ledger directory once, private to you, outside every store,
   workspace and input: `mkdir -m 700 /path/to/host-ledger`. Submissions never
   create it.
2. Write a budget file for this host: each GPU's UUID, hardware and memory
   ceiling, plus host memory, CPU slots and the maximum number of concurrent
   operations. Add `"max_queued_operations": 2` to allow up to two waiting
   operations; omit it or use zero to refuse submissions that must wait.
   Leave memory headroom for these waiting processes. The [budget format](../../core/runtime_control/scheduling.md#budget-intake-run-invariants-and-child-environment)
   lists every field. Nothing in it is guessed for you.
3. Add a `resources` object to each candidate submission saying what that run
   needs, for example
   `{"gpu_count": 1, "vram_gib": 3.0, "vram_source": "configured_cap", "host_memory_gib": 8.0, "cpu_slots": 2, "time_budgeted": false}`.
   Set `time_budgeted` to `true` when the run uses a training time budget. A GPU
   run must also list `CUDA_VISIBLE_DEVICES` in `request.environment_names`;
   that is how the run receives the GPU it was given. The `vram_gib` you declare
   is what the ledger reserves. The run itself does not yet check that it stays
   within it, so declare at least the run's own VRAM budget. Only `candidate`
   submissions and research-loop resumes are accepted with a budget; other kinds
   are refused with `resources_required`. A resume reuses its first run's
   `resources`, or brings its own when that run had none (see
   [Stop, pause or resume a research loop](#stop-pause-or-resume-a-research-loop)).
4. Submit every candidate with the same ledger directory and budget file. The
   two flags always go together:

   ```sh
   .venv/bin/python -m tools.candidate_operations submit \
     --store-config store-a.json --request submission-a.json \
     --host-ledger /path/to/host-ledger --host-budget host-budget.json
   ```

A placed submission returns `starting`, the same as before, and its operation
directory gains `placement.json`, which names the GPU it was given. If the budget
is currently full, the submission returns `queued`: it waits its turn, in the
order submissions arrived, and starts by itself once earlier runs end (status
shows `queued` until then). To drop a waiting run, cancel it; it is removed from
the queue without running. Waiting processes defer PyTorch loading. Once the
queue reaches `max_queued_operations`, submission returns `host_queue_full`
without starting another process; retry when space becomes available. A run that could never fit is refused with
`resource_refused`. Two runs sharing one GPU slow each other
down, which can change what a time budget admits. So a `time_budgeted` run is only
placed on a GPU no other run is using, and no run is placed beside it. If every
GPU is in use, it waits in the queue. If you accept that contention, set
`"acknowledge_shared_gpu_time_budget": true` in the budget file before the first
submission. Changing the budget file while runs hold reservations is refused with
`budget_mismatch`. If a submission or a release reports `ledger_format`, this
SIDERIUS version cannot read the ledger file (another version wrote it, or it is
damaged). Wait until the runs it
lists have ended, move the named `ledger.json` aside, and retry.

A graph run can also run its independent nodes at the same time. To allow it,
add a `parallel` block to the run request that says what one node of each kind
needs (`gpu`, `vram_gib`, `host_memory_gib`, `cpu_slots`), for example
`{"capabilities": {"validation": {"gpu": true, "vram_gib": 2.0, "host_memory_gib": 4.0, "cpu_slots": 1}}}`.
Kinds you leave out run one at a time, as today. With a ledger, the run reserves
only what its nodes can use at the same moment (for example, two checks that can
run together, not every node in the graph), and it waits in the queue like any
other run until that fits. If its nodes together need more than the host has,
the run still starts and simply runs fewer of them at once. Only a single node
that needs more than the largest GPU (or more memory or CPU than the budget) is
refused, with `parallel_unit_exceeds_capacity` and a message naming that node. Without a ledger, the block must also carry its own
`budget`. The exact rules are in the
[worker contract](../candidate_worker/candidate-worker-contract.md#parallel-dispatch).

Before starting work, a placed child checks that its reservation is still held.
If that check cannot acquire the ledger lock within 30 seconds, the operation
ends without running and reports `host_reservation_busy`. This indicates lock
contention; retry as a new operation after contention clears.
`host_reservation_unconfirmed` means the reservation could not be verified for
another reason, such as removal or an unreadable ledger.

Only waiting runs poll the ledger. A finished run's reservation, including one
that reported `host_reservation_busy`, is returned once the ledger confirms that
the operation and sandbox processes have ended. The next waiting poll or
submission performs that check. The busy result alone does not release capacity.
If a crash leaves a reservation behind, release it explicitly:

```sh
.venv/bin/python -m tools.candidate_operations release-reservation \
  --host-ledger /path/to/host-ledger --operation-id OPERATION_UUID
```

If the operation's processes or its sandbox still appear to be running, the
release is refused with `session_live`. The ledger only protects launches that
name it. The [ledger contract](candidate-operations-contract.md#host-reservation-ledger)
lists every refusal and its limits.

## Run a captured native chain

For a captured native chain, first create a dedicated empty envelope under an
allowed candidate root. Declare its absent `workspace` child in the native-chain
source and create the capture using the [native-chain route](../native_chain/README.md).
The outer directory is the envelope; the native shell creates its `workspace`
child. Ask your coding agent to use the
[complete construction recipe](candidate-operations-contract.md#construct-a-native-chain-operation)
to generate `chain-operation.json` outside the envelope. Review the capture path,
task-input and data directories, timeout, observation limits and sandbox access
with it. The recipe reads the reviewed capture and prepares the operation identity
automatically.

Reuse that saved JSON for retries; do not generate a new request to recover a lost
submission response. For real provider routes, select the required credential
names and bind their values using the credential instructions above.

The sandbox must observe the same hardware facts as the capture. If the reviewed
runtime requires GPU visibility, select the required character devices under
`/dev`; a GPU device node (`/dev/nvidia<N>`, or `/dev/dxg` under WSL2) makes the
sandbox add what that GPU needs beside it, such as read-only `/sys`
([GPU tasks](../workspace_sandbox/README.md#gpu-tasks)). Empty device access works only when that
captured runtime can be verified without those devices. The operation adapter
supplies the exact checkout, interpreter and Git metadata access.

Review and submit the saved request:

```sh
.venv/bin/python -m tools.candidate_operations review --store-config store.json --request chain-operation.json
.venv/bin/python -m tools.candidate_operations submit --store-config store.json --request chain-operation.json
```

For larger result files, add `max_evidence_read_bytes` to `chain-operation.json`
before submitting a new run. It limits the total bytes read from result and
manifest files; `input_max_bytes` still limits each file. The separate
`max_observation_bytes` limits the short status summary. JSON parsing may use more
RAM than the encoded files: the read budget does not include that overhead.
Already submitted runs keep their original limits. GUI, Professional and
Assistant use the same request and reader.

Retain the request UUID for retries. Existing status and log commands keep working
after submission exits. Read shell outcome, cleanup and checkpoint verification
separately: a completed process is not a scientific success. The native shell
schedules iterations; this fresh-launch route does not reuse existing workspaces. See the
[operation contract](candidate-operations-contract.md#captured-native-chain-operation)
for request fields, byte limits, recovery and evidence meanings.

## Read reported tokens

Read the same provider-reported counts shown in Monitor:

```sh
.venv/bin/python -m tools.candidate_operations tokens \
  --store-config store.json --operation-id OPERATION_UUID
```

For a native chain, this covers the whole run, including continuations. Parent
and continuation IDs show the same cumulative ledger; do not add them together.
Missing counts stay unavailable. Token monitoring does not reread scientific
result files or establish complete billing. The response identifies whether the
run identity matches retained records or comes from the current run identity file.
Professional, Assistant and GUI use this same reader.

## Stop a running candidate now

Use this when a candidate run is still `active` and you want it to stop at once,
for example because it is spending paid API calls. It works for `candidate`
operations and resumed loop segments. A run that is still `queued` for a GPU
is removed from the queue and never starts; its status then reads
`operation_failed` with reason `cancelled_while_queued`.

```sh
.venv/bin/python -m tools.candidate_operations cancel \
  --store-config store.json --operation-id RUNNING_OPERATION_UUID
```

The answer means the request was recorded; it is safe to run the command again.
The run is asked to stop within half a second and is force-killed one second
later if it has not exited, including a model call in progress. Check `status`
until `receipt.status` is `cancelled`. Files written so far stay in the run
workspace, and the log and reported tokens stay readable; no candidate result is
produced. A
call that was in flight may still be billed by the provider without appearing in
the token report. A cancelled loop cannot be resumed; use `pause-loop` instead if
you want to continue later.

If the run already finished, the command refuses with `terminal` and changes
nothing. `starting` means the run has not started yet; try again in a moment.
`not_running` means its process is gone, so there is nothing to stop. The [operations contract](candidate-operations-contract.md#cancel-an-active-candidate-operation)
defines the full rules.

## Stop, pause or resume a research loop

These steps are for a saved workflow that repeats as a research loop. The
browser console offers the same actions in Monitor.

1. Stop ends the whole run after the current iteration. Pause ends only the
   current part of the run (a segment) after the current iteration, and you can
   resume it later:

   ```sh
   .venv/bin/python -m tools.candidate_operations pause-loop \
     --store-config store.json --operation-id RUNNING_OPERATION_UUID
   ```

   Use `stop-loop` instead of `pause-loop` to stop. The answer means the request
   was recorded; check `status` until the run reports `paused`, `stopped` or
   `completed`. If the request arrives during the last iteration, that iteration
   finishes and the run reports `completed`.

   To end a loop that is already paused, use `stop-loop` with its paused operation
   UUID. Completed results are kept, and the loop cannot resume afterward. This
   can succeed even when Resume is unavailable, such as when unfinished files
   occupy the next iteration's folder. The worker must have finished cleanly;
   an active or uncertain successor still prevents End.

2. To resume a paused loop, review it and save the resume request once:

   ```sh
   .venv/bin/python -m tools.candidate_operations write-loop-resume \
     --store-config store.json --operation-id PAUSED_OPERATION_UUID \
     --output loop-resume.json
   ```

   To give the next iterations your advice, write it as plain text in a file and
   add `--advice-file advice.txt`. The proposal step of every iteration this
   resume runs receives it after any advice the workflow already declares. It
   replaces the advice of an earlier resume. Use at most 4000 characters, with no
   control characters other than line breaks and tabs. Windows (CRLF) and Unix (LF)
   line breaks both work. If the advice is refused,
   nothing is saved and the command exits with status 2.

   **Resuming under a shared host ledger.** If you will submit with
   `--host-ledger` and `--host-budget` (a
   [shared host ledger](#share-one-gpu-budget-across-operations), where each run
   reserves part of the host budget before it starts), check whether the loop's
   first run had a `resources` object:

   - It had one: add nothing. The resume reserves the same `resources`.
   - It had none: write the resumed part's needs to a file, for example
     `resources.json` containing
     `{"gpu_count": 0, "host_memory_gib": 8.0, "cpu_slots": 2, "time_budgeted": false}`
     (the format of step 3 there), and add `--resources-file resources.json`.
     Each resume of such a loop needs its own file.

   An invalid file saves nothing and exits with status 2
   (`invalid_input_or_record`). Whether the declaration fits is checked at
   `submit`: a missing one is refused with `resources_required`, one beside the
   first run's own `resources` with `run_resources_conflict`, and one submitted
   without `--host-ledger` with `host_ledger_missing`. After such a refusal, write a
   new request file with a new `--output` name; the saved file cannot be changed.

3. Make the same provider API keys available in this shell as for the original
   launch, then submit:

   ```sh
   .venv/bin/python -m tools.candidate_operations submit \
     --store-config store.json --request loop-resume.json
   ```

The resumed part gets a new operation UUID; pause it by that UUID. Keep
`loop-resume.json` and resubmit it unchanged after a lost response. Stopped,
failed or finished loops cannot be resumed. Python and full rules are in the
[operations contract](candidate-operations-contract.md#control-an-authored-loop-from-code-or-the-cli).
The next section is for native chains only.

## Continue a captured native chain

Use this code/CLI route when a detached native chain ended after a verified
iteration and the next iteration directory does not yet exist. The original
operation must have exited with confirmed cleanup. Failed or partial iteration
directories, stop markers and uncertain cleanup are refused. The console does
not yet offer this action.

1. Keep the original capture, inputs, checkout and environment. The initial run
   must already have used a checkout supporting continuation; older captures
   cannot be moved to a newer checkout to gain it. Inspect eligibility:

   ```sh
   .venv/bin/python -m tools.candidate_operations review-resume \
     --store-config store.json --operation-id PREVIOUS_OPERATION_UUID
   ```

2. If the result is `ready`, check the reported workspace, next iteration and
   original target. Ask your coding agent to follow the
   [continuation construction recipe](candidate-operations-contract.md#construct-a-native-continuation)
   and save `resume-operation.json`. `not_needed` means the target is already
   reached. Bind the same provider credentials required by the original request.

3. Submit explicitly:

   ```sh
   .venv/bin/python -m tools.candidate_operations submit \
     --store-config store.json --request resume-operation.json
   ```

Continuation gets a new operation UUID and keeps the same native run, workspace,
scientific settings and target. Retain the new JSON for lost-response retries;
submitting that same UUID again only reconnects. Status preserves each operation's
original terminal and reports current verified progress separately. Check the
new operation's native outcome and checkpoint evidence. Professional and Assistant
use this same route. A refusal does not authorize deleting locks, clearing stop
markers, recapturing inputs or changing the target.
