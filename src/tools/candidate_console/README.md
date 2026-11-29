# Local candidate console

Prepare, review and explicitly launch one candidate from a configured scientific
task, or launch an externally reviewed native iteration chain. Reopen status and
logs and reported LLM tokens by operation ID, or view an explicitly configured
read-only candidate-validation example.
A run executes the saved workflow: Propose → Implement → Validate, optionally
preceded by Interpret and followed by Train & Tune, and repeated as a research
loop when the source declares one. Inspect native outputs for scientific
results; completion alone does not certify them.

You need a synced checkout, a working [workspace sandbox](../workspace_sandbox/README.md),
an existing task manifest, data directory and LLM profile for candidate preparation,
or a reviewed native capture for the native-chain route below. Keep configuration,
credentials and outputs in your external project. Run commands from this checkout
using its own `.venv/bin/python`.

Starting from a dataset? Follow [project setup](../../../docs/getting-started/README.md)
with your coding agent first. The browser uses tasks already listed in your
console configuration; it does not create a project or edit those task settings.
Save an explicit [LLM profile](../../../configs/llm/README.md) for the console,
even when using the default models.

## Start from the example bundle

To see the whole console path once before you package your own task, start from
the quickstart example bundle. It holds a small synthetic task package and a
ready experiment setup. Download `siderius-example-quickstart-<version>.zip`
from the [releases page](https://github.com/yuema137/SIDERIUS/releases) when the
release lists it; until then build it from this checkout:

```bash
mkdir -p /absolute/downloads
.venv/bin/python -m tools.release.build_example_bundle --output-dir /absolute/downloads
```

The build prints the path of the zip. Its [README](../../../examples/console_bundle/README.md)
lists six commands: unpack, `init --credential-file`, write the data, import with
`add-task --from-bundle`, `serve`, and open the console. The import checks every
file against the bundle's `SHA256SUMS`, copies the package to
`siderius_workspace/tasks/quickstart/`, registers it as step 2 below does, and
creates the setup `quickstart-research-loop` from a workflow template. It never
overwrites an existing `tasks/` folder.

Run `fetch_data.py` before `add-task`: import finishes with `check`, which needs
`data/quickstart/` to exist. If you imported first and only that check failed,
write the data, then run:

```bash
.venv/bin/python -m tools.candidate_console check \
  --config /absolute/project/siderius_workspace/settings/console.json
```

Do not import the same task again. If you choose `--task-id NAME` when importing,
pass the same `--task-id NAME` to `fetch_data.py` so it writes `data/NAME/`.
A successful data command ends with `Data ready in .../data/NAME`.

## Set up and open the console

1. Create the console workspace inside a directory you own, for example your
   project directory. Pass that parent directory explicitly; there is no default:

   ```bash
   .venv/bin/python -m tools.candidate_console init --workspace /absolute/project
   ```

   This creates `/absolute/project/siderius_workspace/` with these folders, each
   readable only by you (mode 700):

   | Folder | Holds |
   | --- | --- |
   | `settings/` | `console.json`, the access token file `console-token` |
   | `data/` | one folder per task, `data/<task_id>/`, that you fill with task data |
   | `operations/`, `preparations/`, `candidates/`, `runs/` | console state and run outputs |
   | `library/llm/`, `library/advice/` | saved model profiles and advice files; `init` saves the standard model profile as `library/llm/default-<12 hex characters>.json` |
   | `projects/` | a conventional place for workflow editor projects |
   | `tasks/` | one folder per task package, `tasks/<name>/`: its manifest, plugins and declarations |

   On success it prints the configuration file, browser address, token file
   and connection instructions:

   ```text
   Workspace configuration: /absolute/project/siderius_workspace/settings/console.json
   Console address: http://127.0.0.1:8740
   Access token file: /absolute/project/siderius_workspace/settings/console-token
     The console asks for this token when you connect, on this machine or remotely.
     Show it with: cat /absolute/project/siderius_workspace/settings/console-token
     On this machine: open the console address in your browser.
     On a remote server: first run on your own computer
       ssh -N -L 127.0.0.1:8740:127.0.0.1:8740 YOUR_HOST
     then open the console address there.
   ```

   The token locks the console against other users and programs on the machine;
   it is not a model provider API key. Runs read provider keys only from the
   private file named by `credential_file`. To set it while creating the
   workspace, first create that file (see [Credentials](#credentials)), then add
   `--credential-file`:

   ```bash
   .venv/bin/python -m tools.candidate_console init --workspace /absolute/project \
     --credential-file /absolute/private/credentials.json
   ```

   `init` refuses the file unless it is a regular file you own with mode `600`,
   and never prints its contents. It writes the path into a new
   `console.json`; its closing check also checks metadata only, so you can add
   the key later. Explicit `check` and `serve` commands read the file to validate
   its JSON or dotenv format without printing values.
   If `console.json` already exists, `init` does not change it: it creates any
   missing folders, prints the exact `"credential_file": ...` line to add or
   substitute and the `check` command to run next, and exits with status 2.

   `init` is safe to run again. It only creates what is missing; it never
   deletes, replaces or follows a symlink. It refuses a folder that is a symlink,
   belongs to another user, or is writable by your group or by others (for
   example a folder someone else made in `/tmp`). It also refuses a
   `settings/console.json` or library file that is a symlink or has unexpected
   content. Each refusal names the folder or file, exits with status 2 and
   changes nothing that already exists.
2. Register your task. A task package is a folder holding the task composition
   manifest together with the plugins and declarations it names. Copy it to
   `siderius_workspace/tasks/<name>/` (for example `tasks/my-task/task.yaml` and
   `tasks/my-task/plugins/`), put the task data in `siderius_workspace/data/<task_id>/`
   (the folder name, unless you pass `--task-id`), then run:

   ```bash
   .venv/bin/python -m tools.candidate_console add-task \
     --config /absolute/project/siderius_workspace/settings/console.json \
     --manifest /absolute/project/siderius_workspace/tasks/my-task/task.yaml
   ```

   `add-task` adds one entry to `tasks` in `console.json` and changes nothing
   else there. The entry contains:

   | Field | Value written |
   | --- | --- |
   | `task_id`, `label` | the folder name (`my-task`); change them with `--task-id` and `--label` |
   | `task_read_only` | the package folder, so the run sandbox can read the plugins and declarations beside the manifest |
   | `preparation_timeout_seconds`, `candidate_timeout_seconds` | starting values 300 and 3600 seconds; change them with `--prepare-timeout` and `--candidate-timeout` |
   | `candidate_network` | `true`; use `--no-network` to run candidates offline |
   | `candidate_devices` | this machine's GPU device nodes (`/dev/nvidia0`, `/dev/nvidia1`, ..., or `/dev/dxg` under Windows WSL2), found without asking and printed as `candidate_devices: ...`; none when the machine has no GPU device node. `--no-gpu` writes none; `--device PATH ...` writes exactly the paths you give. Control nodes such as `/dev/nvidia-uvm` are not written: the run sandbox adds the ones present at launch |
   | `candidate_environment_names` | the API key names your selected model profile needs (for example `OPENAI_API_KEY`), plus names you add with `--env` |

   Read the printed entry and edit `console.json` if a starting value does not
   fit your task. Add `--dry-run` to print the entry without writing anything. A
   manifest outside `tasks/` is refused unless you add `--external`; then the
   folders holding the files the manifest names are listed in `task_read_only`
   instead; a folder that is `/`, your home folder or one holding the console's
   settings, token or credentials is refused, so move such files into
   `tasks/<name>/`. A task ID that already exists is refused. If someone else changes
   `console.json` before `add-task` checks it, it writes nothing and asks you to
   run it again. Concurrent `add-task` commands take turns checking and saving,
   so one cannot overwrite the other’s update. Stop those commands before editing
   `console.json` by hand; text editors do not use the same lock.

   After writing, `add-task` creates the task's output folders and runs the same
   check as step 3. It ends with `Restart the console to load the new task.`: a
   running console reads `console.json` only when it starts.

   **GPU runs.** List the GPU's device node (for example `/dev/nvidia0`, or
   `/dev/dxg` under WSL2) in the task's `candidate_devices` to give its runs a GPU. Inside the run sandbox,
   starting each GPU training or inference phase also needs evidence that the GPU
   has enough free memory; the framework's GPU admission handles that, and listing
   the device does not by itself prove it. When a run's device
   list contains a `/dev/nvidia<N>` node, the run sandbox itself also mounts the
   host's `/sys` read-only and passes the NVIDIA control nodes this machine has
   (`/dev/nvidiactl`, `/dev/nvidia-uvm`, `/dev/nvidia-uvm-tools`,
   `/dev/nvidia-modeset`, `/dev/nvidia-caps/*`). CUDA needs that metadata to start
   (without it, error 304). A `/dev/dxg` node gets read-only `/sys` and the WSL
   driver libraries `/usr/lib/wsl` instead of NVIDIA control nodes
   ([Windows (WSL2)](../../../docs/getting-started/installation.md#windows-wsl2)
   is experimental). Tasks without a GPU node get none of this; see the
   [sandbox README](../workspace_sandbox/README.md#gpu-tasks) for what becomes
   visible. An older entry that lists `"/sys"` in `task_read_only` keeps working.

   To confirm a GPU task can start CUDA before you launch, run on the machine
   that will run it:

   ```bash
   .venv/bin/python -m tools.candidate_console check --gpu --config /absolute/project/siderius_workspace/settings/console.json
   ```

   Add `--task <task_id>` to probe one task. For each task that lists a GPU
   device node it prints what the sandbox passes, then
   `Task <id>: GPU PASS: 1 CUDA device(s), first: <GPU name>` or
   `Task <id>: GPU FAIL: <cause>`; it exits 0 only when every probed task passes.
   Exceptions appear as a fixed error category in this verdict. The diagnostic
   log on stderr retains the underlying cause for the task author.
   The probe imports PyTorch and allocates one value on the GPU inside the same
   sandbox a candidate run gets, without network or model calls, and stops after
   120 seconds.

   `add-task` refuses a `--device` path that the run sandbox cannot pass (for
   example one that does not exist on this machine). `check` and `serve` only warn
   about such a path, because some nodes such as `/dev/nvidia-uvm` appear only
   after the first CUDA use, and Run review repeats the warning before you launch.
   A run given a GPU node this machine does not have is refused with, for
   example, `GPU device /dev/nvidia3 is not present on this machine`. When a launch is
   refused for lack of a GPU, the cause line says which of three things is
   missing: no device node was passed; device nodes were passed but `/sys` is not
   mounted (CUDA error 304: the run did not get the automatic passthrough, so check
   that the task lists a GPU device node and run `check --gpu`); or CUDA
   failed to start with both present. For that last case the message names the
   driver check for your kind of GPU node. On a native Linux NVIDIA machine, check
   the driver with `nvidia-smi`; if `/dev/nvidia-uvm` is missing on the host, run
   `nvidia-smi` or `nvidia-modprobe -u -c=0` once on the host, because the sandbox
   cannot create it. Under WSL2 (`/dev/dxg`), the driver is the Windows NVIDIA
   driver: run `/usr/lib/wsl/lib/nvidia-smi` inside WSL, and update the driver in
   Windows if it fails. In both cases, do not set `CUDA_VISIBLE_DEVICES` to an
   empty value.

   Older entries that list control nodes such as `/dev/nvidia-uvm` or
   `/dev/nvidiactl` in `candidate_devices` keep working, but a listed node missing
   at launch refuses the run, so prefer listing only GPU device nodes.

   You can also write the task entry yourself. A task needs its `task_id`,
   `label`, `task_manifest`, resource policy and time limits; the
   [configuration example](console-contract.md#configuration) shows every field.
   You can leave out:

   | Field | Used when left out |
   | --- | --- |
   | `llm_config_file` | the model profile selected in `settings/global_settings.json`; `init` selects the standard profile in `library/llm/` |
   | `data_root` | the data folder selected for this task in `global_settings.json`, otherwise `data/<task_id>/` |
   | `preparation_root`, `candidate_root`, `reusable_runs_root` | `preparations/<task_id>/`, `candidates/<task_id>/`, `runs/<task_id>/` |

   Any value you write in `console.json` is used instead; the global settings
   only fill fields that `console.json` leaves out. Then run `init` again with
   the same `--workspace`: it creates the task's output folders, but never
   `data/<task_id>/`. Until you put the task data there, this run ends with
   status 2 and lists `Workspace data/<task_id>: missing`; that is expected.
   Create `data/<task_id>/`, add the data, and run `check` (step 3). If no
   source gives a required field, `init` names it instead, for example
   `task my-task needs llm_config_file` when neither `console.json` nor the
   global settings select a model profile. Browser users can change
   the native run name and three advice fields.

   `console.json` reads `settings/global_settings.json` only when it contains a
   `global_settings` block. `init` writes `"global_settings": {"browser_writable":
   true}` into a new `console.json`, which also lets the browser save settings.
   `init` never rewrites an existing `console.json`, so a workspace created
   before this block existed lacks it; add that line yourself (use `false` to
   read the file but keep the browser from changing it) and run `check`.

   To offer other model profiles, advice files or data locations, list them in
   `console.json` under `llm_profiles`, `advice_files` and `data_roots` (see
   [Global settings](console-contract.md#global-settings)). The settings file
   selects among those entries by ID; it never contains a file path. A data
   location may not contain the token, credential file, `settings/`, `library/`
   or any output folder; `check` refuses it and names the entry.

   A `console.json` without `workspace_root` still works as before: write every
   path yourself as an absolute, canonical path without symlinks, create the
   output parents, and create the token file at `auth_token_file`:

   ```bash
   .venv/bin/python -c 'import os,secrets; p=input("Token file absolute path: "); fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600); os.write(fd,secrets.token_urlsafe(32).encode()); os.close(fd)'
   ```
3. Check the configuration, then start the server in a persistent terminal/session:

   ```bash
   .venv/bin/python -m tools.candidate_console check --config /absolute/project/siderius_workspace/settings/console.json
   .venv/bin/python -m tools.candidate_console serve --config /absolute/project/siderius_workspace/settings/console.json
   ```

   A successful check and `serve` print the same access instructions as step 1,
   starting with `Console address:` and `Access token file:`. The check
   validates configuration paths, file shape and permissions, without proving task
   composition, required key presence, sandbox availability or provider access.
   When a required field has no value, the check names it, for example
   `task my-task needs llm_config_file`. When the manifest names a file the run
   sandbox cannot read (outside the manifest, the data folder, `task_read_only`,
   this checkout and the system folders such as `/usr`), the check names that file; add its package folder to
   `task_read_only`. When a workspace folder is missing or
   unusable, it lists the folder (for example `data/my-task: missing`) and, if
   `init` can create it, prints the `init` command to run.
   Schema errors name the field to fix and the error type, for example:

   ```text
   console.json is invalid at tasks[0].candidate_network (missing)
   ```

   Here `tasks[0]` is the first task in the list. Missing configured source or
   task resource files are reported with the experiment setup/task name and file path.
   Only `127.0.0.1` binding is supported.
4. On your own computer, open the printed console address directly in your browser.
   On a remote server, keep the server session running there and run this SSH
   tunnel command on your own computer first:

   ```bash
   ssh -N -L 127.0.0.1:8740:127.0.0.1:8740 YOUR_HOST
   ```

   Then open `http://127.0.0.1:8740` on your own computer. The first port is the
   one your browser uses (`browser_origin`); the last is the server's `port` on the
   remote machine. If you forward a different local port, set `browser_origin` to that
   exact local address before starting the server; `check` and `serve` print the
   matching tunnel command.
5. On the machine running the console, view the token with:

   ```bash
   cat /absolute/project/siderius_workspace/settings/console-token
   ```

   Open **Home**, paste the console token, and select **Connect**. The token is
   required whether you connect on the same machine or through an SSH tunnel.
   The connection stays available while you switch between Home, Task, Workflow, Run and Monitor,
   and the connect card shrinks to a **Connected** line with **Change token** and
   **Disconnect console**. Reloading or opening a new tab requires Connect again;
   the password field clears immediately and the token stays only in this
   document's memory. Home offers three starting points: **Quick start** (choose a
   task, then create an experiment setup from the ready-made research loop or open an
   existing one; it opens in Workflow, where you set iterations, stop conditions and
   training settings; the first iteration starts cold, so no earlier results are needed),
   **Open a workflow** and
   **Monitor runs**. Before Workflow and Run open, choose a task on **Task**
   (see [Choose a task](#choose-a-task)). On **Run**, a stepper shows where you are: check the inputs and
   prepare, then review and launch; the page updates the status by itself.
   **Help** in the header reopens the tour at any time.
   Tools a first-time user does not need stay hidden until you turn them on in
   **Settings** (header): **Show advanced tools** adds the source editor,
   references, Reload from disk, protocol mapping details and
   raw contract ids on the canvas and in Selection, the model-hyperparameter
   owner, native chains, configured-task
   preparation, the operation-UUID form and recorded examples; **Show developer
   details** adds operation facts, raw token tables, captured resources and save
   internals. The browser remembers both choices.
6. To generate a candidate from the server's configured task, expand **Prepare
   configured task** on Home (Settings › Show advanced tools). Select a task, fill the run name and optional advice,
   and expand **Configured paths** to inspect the inputs and output parents.
   **Prepare request** creates separate UUID child paths. Review the resolved
   workspace, task, models, credential blockers and resource policy before
   **Launch candidate**, which starts code execution and may call paid APIs.
   Native Prepare generates its configured candidate independently of the declaration
   selected in Workflow. Preparation never launches automatically.
7. To observe an admitted operation, choose **Monitor**, select **Recent operations**
   or enter its complete UUID (Settings › Show advanced tools), then Connect.
   A direct `#monitor/<UUID>` link needs no task or editor selection. An explicit
   link takes priority over this browser's last-opened ID for the same store.
   Read the observation time and result before acting. **Workflow training results**
   separates verified iterations; completion does not by itself mean training or
   scientific success. For logs, usage and the controls available to that operation,
   follow [Monitor reported usage](#monitor-reported-usage). Disconnecting does not
   stop work; Stop/Pause/Resume requests need the confirmations described there.
8. To author a configured declaration, choose **Workflow**. Select a node
   to inspect its supported bindings. With **Show advanced tools** on, expand
   **References** for task and external locations, or **Advanced source** for
   exact Python bytes. Review opens the
   exact diff; Save writes those reviewed bytes. Connections, card moves and
   inspector edits collect in one set of pending edits that you review and save
   together. **Undo**/**Redo** (Ctrl+Z / Ctrl+Shift+Z) step through them;
   **Revert to saved** returns to the workflow as it was last saved (Undo brings your
   edits back), while **Reload from disk** (advanced tools) re-reads the file and asks
   first if edits are pending. A `*` in the tab title, an *Unsaved changes* badge and a
   dot beside the version name in the page bar mark pending edits. Switching views retains pending
   edits and review state. A real page exit with pending edits uses the browser's
   unsaved-change guard. Saving does not run the declaration.
   Moving a card or editing a setting rewrites the whole Python file. If that would
   remove comments you wrote by hand, the Save step says how many and which ones
   before you confirm. Saving changes into a read-only file is refused ("This file is
   read-only on disk"); make the file writable, then select **Save version** again.
   If the content already matches the file on disk, saving shows **Nothing to save**,
   even when the file is read-only.
   If the file changed on disk while you edited (for example, you saved it from
   another tab), the page shows **This workflow changed on disk** with what changed.
   Choose **Reapply my changes onto latest** to keep your edits, or **Reload from
   disk** to drop them. **Version history** (`⋯` menu) lists each saved version;
   **View** shows what changed, and **Restore this version as a draft** loads an older
   version as unsaved changes that you save like any other edit.
   The **Research loop** panel adds or removes the loop, its iteration limit and its stop conditions.
   An **iteration** is one pass through the research loop: Interpret results → Propose model →
   Implement → Validate → Train & tune. A **tuning round** plans and runs one training
   configuration inside Train & tune; **Tuning rounds per iteration** sets its limit
   independently of **Final iteration**. A tuning round can need several attempts.
   A **Judge** stop condition takes what the judge should look for, the first iteration it
   judges after, and what a failed judge call does; the judge model and its call limit
   come from the console operator's model settings.
   Each stop condition has **When met**: **Stop** (the default) ends the loop early;
   **Pause and ask me** pauses it and waits for you on Monitor. After you resume, the
   same condition asks again only after a new stretch counted from that pause (a
   no-improvement condition needs its full number of iterations again; a metric threshold
   asks once). Conditions set to Stop are checked first.
   For reusable task packages, [bind a task version](#bind-a-task-version) first.
   Until the canvas has a module, it says what to do next and offers **Start from a
   template**; the 4-step tour is a link below it and under **Help**.
   Save behavior and concurrent-writer notes are under **Details** (Settings ›
   Show developer details). After a successful save, **Next: Run** opens the **Run**
   page; it stays disabled, with the reason in its tooltip, while edits are unsaved or
   the project is not enabled for runs.
   A step line (Task › Workflow › Run › Monitor) shows where you are.

The entry URLs are `/#home`, `/#workflow`, `/#run` and `/#monitor`. Old
`/#slow-control` links (the page's former name) open Monitor, and an old
`/editor.html` link redirects to `/#workflow` before asking for credentials.
Connection sharing applies within one document; separate tabs/windows connect
independently.

## Choose shared settings in the browser

The **Settings** page chooses a shared model profile and each task's data folder.
A task's explicit values in `console.json` take priority; workflows keep their own
values. This page is separate from the header's browser-only display settings.

1. Open **Settings** and connect. Folders are on the console server, not on your
   computer. **Values in effect** shows what the running server uses and where
   each value comes from; new-run reviews show these origins too.
2. Under **Models**, choose a profile. Each card names the provider keys it needs,
   never their values; **Show routes** lists each step's provider and model.
   **Import from this computer…** checks a profile before adding it to the server's
   library. Select the imported file, then save your choice.
3. Under **Data folder**, choose a root and subfolder, then **Use <folder>**.
   Only operator-approved locations are offered; links cannot be selected.
   A task with its own `data_root` shows **Set in console.json** instead.
4. Under **Advice**, choose a file or **None**, or import a command-line advice file.
   This choice is stored only: runs still use the advice written in each workflow.
5. Select **Save settings**, then restart the `serve` command. Until restart, the
   page shows **Saved; active after server restart** and lists pending changes;
   the running server keeps its active values. If another writer saved first,
   choose **Reload** and apply your changes again.

Saving, importing and exporting require `"global_settings": {"browser_writable":
true}` in `console.json`; otherwise the page is read-only. Invalid choices are
refused. For an unusable settings file or missing workspace folders, follow the
page's repair guidance; **Workspace** shows an init command when it can help.
Imports never replace or delete library files. The
[Settings contract](settings-page-contract.md#settings-page-and-routes) describes
file checks, recovery, shared-writer rules and the detailed API.

### Copy a workflow's model profile and advice to files

**Export a workflow** writes plain files on the server under
`siderius_workspace/exported_configs/<export name>/`:

| File | Use |
| --- | --- |
| `workflow.py` | The workflow exactly as last saved; keep it as a record or copy it into an editor project. |
| `llm.json` | The selected task's active model profile, for `--llm_config`. |
| `advice.json` | The workflow's own advice, for `--advice`; omitted when it has none. |

1. Choose the experiment setup, task and an unused export name, then **Export**.
2. Check the server location in the success message. **Download** saves a file to
   this computer; exporting alone leaves it on the server.
3. To use the profile and advice in a command-line run, pass those files as shown
   in [your first run](../../../docs/getting-started/first-run.md).

Export uses the running server's active settings, excluding settings pending a
restart, and the saved workflow, excluding unsaved edits. It does not add the
configured console credentials, token or credential-file path to the export.
Existing export names are never overwritten. A changed or invalid saved workflow
or invalid profile/advice is refused; the server log has diagnostic details.
Saving and exporting do not launch a run.

## Edit existing circuit connections

Open your configured workflow project in **Workflow builder**. Changes stay in a
local draft until you save a version; they do not change an existing captured run.

1. Select an output socket on a node, then a highlighted input to connect them.
   Socket labels name the data they carry, such as *Model plan*. Select a node to
   see the same connection choices in its inspector, including external inputs.
   Press Escape or right-click to cancel a connection gesture.
2. To add a node, click or drag it from **Modules**, or use **+** beside an
   unconnected output. Drag node headings to arrange the canvas. Undo, Redo and
   **Revert to saved** cover these draft edits.
3. Connect every required input. Missing inputs appear in red, and **N problems**
   above the canvas lists them. **Save** stays disabled with a reason until the
   required connections are complete. If an input such as storage has no source,
   select the node and open **Create external input…** under that input. An
   ordinary workflow asks for a project-relative JSON file path, such as
   `inputs/build_store.json`. A reusable workflow accepts only managed inputs,
   supplied when the run is prepared, so it has no file path to enter. Choose
   **Create and connect** to add the input to the draft.
4. For a task-bound workflow, select its matching task version and acknowledge
   the findings. Press **Save** to check the workflow. If the check succeeds, name
   the version and press **Save version** in the row that opens to write the
   checked source. Saving source does not launch work. Prepare a new run on the
   Run page to check its supported execution profile.

For version history and the exact review/save boundaries, see the
[Editor page contract](editor-contract.md). Canvas navigation and keyboard controls
are detailed in the [shared Workflow layout](console-contract.md#workflow-page-bar-save-step-and-canvas-controls).

## Choose a task

A task packages your scientific problem: its data, model input and output,
objective, scores, Health checks and locked settings. **Task** reads that package;
it does not edit it or launch a run.

1. Connect and open **Task**. Select a configured task from the left list; a single
   task is selected automatically, and the browser remembers your choice for this
   console. The list shows its version or **unversioned**. If no task is registered,
   follow step 2 of [Set up and open the console](#set-up-and-open-the-console)
   to add your package, then restart. If the list could not be loaded, select **Retry**.
2. Wait while the panel says **Reading the task package in the sandbox…**; it
   updates itself. A ready summary shows the package facts. If the package **could
   not be read**, the panel names the stage and error category: ask the task author
   to inspect the server log, fix the cause and press **Refresh**. Raw exception
   text stays out of the panel and Workflow task-check details because it may
   contain private paths or credentials. If the summary is **not available**, follow
   its hint about the missing sandbox, data folder or other prerequisite, then Refresh.
3. Check the task version and any mismatch warning, data, model input/output,
   objective and locked settings before building a workflow. The main score states whether higher or lower is
   better; **Recording** metrics do not rank candidates. A failing **Blocking**
   Health check makes a candidate invalid; **Recording** checks only record results.
   Data totals can be lower bounds; a split marked **not declared** is not a zero
   count. **Count samples** asks the task to count in the sandbox and may read data.
   Run policy shows time limits, network and devices, including any missing-GPU
   warning; credential names appear, never their values. The
   [Task page reference](task-page-contract.md#task-summary-read-only-task-panel)
   lists all fields, including plugins, output naming and exact package identity.
4. To change the package, work with its author or your coding agent, then press
   **Refresh**. Do this after edits to plugins, declarations, Health configuration
   or other package code; those changes do not automatically refresh the summary.
   Open **Workflow** to create a new run. Workflow and Run ask **Choose a task first**
   when none is selected; an existing operation can still be opened directly in
   **Monitor** without choosing a task.

## Create an experiment setup and run it

An experiment setup is one workflow for one task. A task can have several setups (for
example a research loop and a single step); every run belongs to one setup.

1. Choose the task on **Task**, then open **Workflow**. The select in the page bar lists
   this task's setups. Older workflows from `console.json` that match no configured task
   appear under **Other workflows (no configured task)**.
2. Select **New setup…**. Choose how it starts: a template (the research loop with your
   own advice is preselected) or **Blank**. Enter a label and select **Create setup**.
   The console writes `siderius_workspace/projects/<setup id>/workflow.py` and opens it.
   If another console has updated the setup list, creation is refused instead of
   overwriting that update. Restart this console and try again. If a folder was
   already created, the refusal names it; its files are kept for recovery.
   If the dialog says creating setups is turned off, the console operator adds
   `"experiment_setups": {"browser_creatable": true}` to
   `siderius_workspace/settings/console.json` and restarts the console.
3. Edit the workflow and select **Save**, name the version and **Save version**.
4. Select **Next: Run**. The Run page names the setup and its task ("Setup: … · Task:
   …"); the task is fixed by the setup, so you only check the inputs and prepare.
5. **Runs of this setup** at the bottom of the Run page lists this setup's runs, newest
   first; select one to follow it in **Monitor**.

When you add a **Metric threshold** stop condition, the metric field starts with the
task's main score and suggests the task's other metrics, once the Task tab has read the
task package.

If a setup's task references no longer match its task, the Workflow page shows a
warning with a button that opens **Task version** on the Task tab, where you update them.
**Quick start** on Home does steps 1 and 2 for you with the research-loop template.

The **Task version** card below the panel is where you switch the task version an
open workflow uses; its findings then open in the Workflow save step. See
[Bind a task version](#bind-a-task-version).

## Bind a task version

The task chip in the Workflow page bar shows the setup's task, for example
`Task: Quickstart`, and the pinned version when there is one. Versions are optional:
when the task declares versions and the workflow pins none, a separate
`Task version: not pinned` note appears beside the chip. Click the chip
to open the **Task version** card on the **Task** tab. That card states which task package and
version the open workflow uses. Versions are offered only for configured tasks
that declare `task_revision`; otherwise the panel says that none are configured.

In the **Task version** card, explicitly choose a configured task package/version and
**Update workflow references**. The console returns to **Workflow**, where the save
step shows the Python diff and the task findings; confirm them and **Save version**. An unbound reusable workflow requires a separate
confirmation to adopt its currently observed snapshot; save that binding before
editing its scientific settings.

You can switch checked task versions for a Propose → Implement → Validate workflow,
including one proposal with several implementation branches, or several independent
proposals with their own implementation and validation branches. The switch preserves
those branches and their shared advice. Keep both task directories available and
unchanged.
Review changed data declarations, metrics and guidance, along with retained advice;
Save checks compatible inputs and outputs again. Training workflows and other
unsupported forms explain why the switch is blocked. Existing runs stay unchanged.
See the [exact support boundary](../workflow_authoring/authoring-contract.md#changed-task-versions-for-fresh-candidates).

Save pending source or inspector edits before Update. For bound edits, select the
matching configured choice and use the ordinary **Save** first.
Choosing a version alone never changes source. Both Professional and Assistant
collaboration use this flow. Saving affects future captures; preparation and launch
remain separate, and existing runs keep their captured binding.

## Prepare saved source or open an existing run

The Run page captures a saved workflow, then launches that capture only when you
ask. Saving source, preparing inputs and launching a candidate are separate steps.
The operator must enable your project in `runnable_editor_projects` and configure
its task and existing `reusable_runs_root` in `console.json`, then restart the
server. The [Run contract](run-page-contract.md#reusable-capture-consumption)
describes the required roots, source/task agreement and output restrictions.
An [experiment setup](console-contract.md#experiment-setups) can create the project
without editing console.json; its `projects/` folder cannot be a task data input.

1. Connect, choose the task on **Task**, and open **Workflow**. Review and **Save**
   any edits, resolve conflicts, then **Next: Run**. An already saved supported
   workflow needs no extra Save.
2. On **Run**, choose **Workflow version** in the page's first step. **Latest saved**
   uses the current file; named versions show their name, time and short SHA-256.
   Choose the configured task and resources, enter a run name and **Check inputs**. Inspect the source,
   data, model profile, destinations and limits. Changing task paths or execution
   limits requires an appropriate task choice configured outside the browser.
3. **Prepare** captures that version into `runs/<UUID>/inputs/`; `workspace/`
   remains absent. Preparation is offline and does not need provider keys.
   The page reads its status automatically while Run is visible and connected.
   You can choose **Watch in Monitor** for more detail; preparation does not
   launch a candidate.
4. When the result is **prepared**, **Open prepared run**.
   For runs prepared through Python or CLI, expand **Run an earlier prepared run instead**,
   select the **Prepared run**, then **Open this prepared run**.
   Before review, leave **Seed** under **Optional settings** blank to generate and
   record one, or supply your own. If the console asks for host resources, declare
   them now. Then **Review prepared run** and inspect the returned model routes and
   credential readiness: this checks key names in the configured file, not provider
   authentication or reserved resources. Changing the seed or a reviewed host
   reservation requires another review.
5. **Launch run** explicitly starts Propose → Implement → Validate and,
   when declared, native Tune. It may call paid APIs and use training resources.
   Choose **Watch in Monitor** for its outcome; prepared inputs do not establish
   accepted validation or scientific success. Later source edits do not alter it.

An older version leaves the current `workflow.py` untouched. Review its name and
short SHA-256; a missing or damaged recovery copy refuses preparation.
**Prepare the current version instead** returns to the Run page's first step with
**Latest saved** selected; it does not start preparation automatically.
For a failed step, read its cause and open Monitor for logs. Preparation's native
log is `inputs/preparation/worker.log`; parent-process errors are in the operation
log. After a failed preparation, use **Start over** when offered. For a finished
candidate, use its offered next action, such as **Start another run**; a definite
pre-admission refusal may offer **Discard refused launch and review again**.
These actions do not stop work. Keep an unconfirmed request's UUID rather than
starting another run. A failed, stopped or timed-out run cannot resume; a clean
paused loop can be reviewed in Monitor as a new segment of the
same run ([Python/CLI controls](../candidate_operations/README.md#stop-pause-or-resume-a-research-loop)).

Keep the same operation UUID after a lost response or reconnect. The page reads
status automatically while Run is visible and connected; **Watch in Monitor**
opens that operation. An offered **Retry same preparation** or **Retry same launch**
reuses its retained request. The browser saves preparation and launch
intents before dispatch; storage failure blocks sending. Source changes never
remove an unresolved intent. Wait for confirmed process exit or launch failure
before dismissal/new work; only an initial definite refusal before admission can
be discarded. A blocking operation's Monitor link helps inspect it;
unknown or finishing state does not prove that its resources are free.
No reconnect automatically launches work or creates a replacement UUID.

A live server can recover an admitted preparation after its source or credential
file disappears; restarting still validates configured resources. A successfully
prepared capture is independent of later editor changes. Pending configured-task
and native-chain requests belong to their producing operations store: another or
unknown store blocks checks/retries while retaining the UUID and frozen request.
Reconnect to the original store. Reload preserves reusable intents, but a native
launch's page-memory payload is lost; its UUID remains available for monitoring.

## Run a configured native chain

A native capture records reviewed inputs for Interpret → Propose → Implement →
Validate → Tune. Create it with the [native capture setup](../native_chain/README.md)
before using this advanced Home entry; it runs independently of the editor.

1. The operator adds `native_chain_choices` to external `console.json`, with a
   choice ID, label and capture-backed request, destination, resources and forwarded
   credential names. The [native-chain contract](run-page-contract.md#configured-native-chains)
   specifies the fields. A native-only console needs no task or editor project.
2. Check/start the console, Connect and enable **Settings › Show advanced tools**.
   On Home, select the capture and **Review native capture**. Inspect the run name,
   final iteration, workspace, input identities, policy and credential readiness;
   consult the original capture for complete scientific settings.
3. **Launch native chain** explicitly. Keep the UUID shown before submission and
   **Open native monitor**. Read process state, cleanup, native outcome and
   checkpoint integrity separately. Completed processes and missing evidence do
   not establish scientific success. The token table is cumulative, including
   continuations.
4. After a lost response, reconnect to check that UUID or use **Retry same native
   launch** while unconfirmed. Reload its Monitor link without choosing a task or
   editor. After confirmed admission, **Review another native capture** clears the
   form; it does not stop the prior operation.

Each destination needs a new externally reviewed capture and fresh envelope
(the parent directory reserved for that operation).
Pinned-source changes may refuse dispatch. The console does not edit native
captures or offer native-chain Stop/Resume. Unsaved editor drafts survive navigation.
A monitor-only server can keep the same store/access configuration and remove
choices/projects. If a configured credential file is unavailable, repair it or
omit `credential_file` before restart; known UUIDs remain readable after capture
or source removal.

## Credentials

The two private files have different jobs:

| Configuration field | File contents | Purpose |
| --- | --- | --- |
| `auth_token_file` | Random token generated by step 2 | Unlock this local console |
| `credential_file` | JSON object of string names and values, or dotenv `NAME=value` lines | Supply selected provider keys and other declared runtime variables to a candidate |

To share this host's GPUs with runs started elsewhere (for example from the
command line), add a `host_ledger` entry that names the same ledger directory and
budget file those runs use: `"host_ledger": {"ledger_root":
"/absolute/private/host-ledger", "budget_file": "/absolute/host-budget.json"}`.
The [operations guide](../candidate_operations/README.md) explains how to create
both. The console checks them when it starts and refuses to start if either is
wrong, so a mistake never makes runs skip the ledger.

Then, on **Run**, open **Host resources and parallel nodes** before you review:

1. Tick **Declare this run's resources** and enter what the run needs: GPU or no
   GPU, its GPU memory, host memory and CPU slots, and whether it uses a training
   time budget. With a ledger this is required; nothing is filled in for you.
2. Optionally tick the node kinds that may run at the same time, with what one
   node of that kind needs. Kinds you leave unticked run one at a time, as before.
3. Click **Review prepared run**. The review lists what you entered; changing it
   afterwards asks you to review again.

To allow waiting runs, set `max_queued_operations` in the shared host budget
file to a positive limit. When the host is busy and the queue has room, the run
shows **queued** and starts by itself when earlier runs finish. Otherwise the
submission is refused with `host_queue_full`; retry when capacity is
available. Stopping a queued run removes it before it starts ("Cancelled before
start"). Native chains always run one step at a time, outside the ledger.

For example, if your saved `llm.json` uses OpenAI routes, set
`candidate_environment_names` in that task's `console.json` entry to
`["OPENAI_API_KEY"]` (`add-task` writes these names for you). Set
`credential_file` to a private absolute path such as
`/absolute/private/credentials.json`, either with `init --credential-file`
(step 1) or by adding the line to `console.json` yourself. Its contents have this
shape (placeholder only; replace it privately with your key):

```json
{
  "OPENAI_API_KEY": "REPLACE_WITH_YOUR_PRIVATE_OPENAI_KEY"
}
```

Create the file privately, owned by the user running the console, with mode
`600`, then edit it locally in your editor. This creates an empty file with that
mode (the folder must already exist); skip it if the file already exists:

```bash
(umask 077 && touch /absolute/private/credentials.json)
```

For an existing file, set that mode with:

```bash
chmod 600 /absolute/private/credentials.json
```

You can instead point `credential_file` at an existing dotenv file owned by you
with mode `600`. Prefer one kept outside the source tree; a checkout's `.env`
also works. A file whose first non-blank character is `{` is read as JSON;
anything else is read as dotenv
(comments, `export` and quotes allowed; `${...}` is not expanded). Only the
declared names are passed to the candidate; other entries are ignored.

Use only the keys required by your selected providers, plus any other explicitly
declared runtime variables. Find each provider's key name and model-selection
requirements in the [provider key table](../../../docs/getting-started/installation.md#api-keys).
Match the names in the private file and `candidate_environment_names` to your
reviewed profile. Do not put values in
`console.json`, commands, browser fields or version control. A placeholder is not
a working key; presence does not prove authentication, quota or network access.

After Prepare verifies the selected task, review shows the required provider names,
names omitted from `candidate_environment_names`, and names present or missing in
`credential_file`. A known blocker disables **Launch candidate**. Follow the repair
message: changing allowed names needs restart and a new Prepare; changing values
in the same private file needs **Refresh readiness**. No key value goes to the
browser. This check proves name presence only, not provider access or quota.

At Launch, the console rereads `credential_file` and passes only the declared
names; missing or empty declared values block submission. Shell exports and a
project `.env` that `credential_file` does not name do not satisfy this console
binding. Downstream dotenv loading is
legacy compatibility, not a setup step or a reliable credential source.
Preparation is offline and does not need provider keys.

Restart the server after changing `console.json` or saving **Settings**, including task paths, model
profile selection, resource policy, allowed names or private-file paths. Such
changes can require a fresh Prepare. Updating values at the same credential-file
path takes effect on the next Launch without restart; the file must still pass
the private-file checks. For a changed model profile, prepare and review again
before launching.

For direct CLI or coding-agent launches, use the separate
[API-key procedure](../../../docs/getting-started/installation.md#api-keys):
trusted shell-compatible external files or managed environment injection are
supported there. A JSON credential file cannot be sourced by a shell.

## Monitor reported usage

Monitor shows what the console last verified about an admitted operation. Select
it from **Recent operations** or open its UUID link, then Connect; no task or
editor selection is needed. The list belongs to this operations store, not every
run folder on disk. An explicit UUID link takes priority over the remembered ID.

1. Read the outcome and observation time. **Last observed** means the view is stale,
   not that work stopped. A result can be available while its worker is finishing;
   an unknown outcome remains unresolved. **Final status** labels an observed
   operation that ended, with its process exited and no finishing work reported;
   paused observations can still read **Current status**. Logs are read afterward.
   Automatic polling stops after a terminal observation once the server reports
   the log missing or all its reported bytes have been read.
2. Expand **Workflow training results**. Each verified iteration has its own
   **Train & tune node execution** and **Train & tune outcome**: a node can run
   without completing a tuning round. Failed proposal attempts do not count as
   completed iterations; skipped nodes were not run. Iterations are never combined
   into a score or ranked against each other here.
3. Check the reported metric and direction, rounds, attempts, best and best valid
   scores and any ranking refusal. Missing evidence is **Unavailable**, not zero.
   Validity comes from the native Health/report rules; finishing a process is not
   proof of scientific success. Monitor does not show every per-attempt Health
   check: inspect the [native outputs](../candidate_worker/README.md) for details
   and [training settings](#edit-reusable-training-settings) for result standing.

Use only the controls the server offers for this operation:

| Control | What happens |
| --- | --- |
| **Stop at next boundary** | Records a request to end the loop after its current iteration; wait for the receipt. |
| **Pause at next boundary** | Requests a pause after the current iteration. Only a confirmed clean pause can be resumed. |
| **Review resume**, then **Resume loop** | Starts the next iteration in a new segment of the same run, with its own operation UUID. |
| **End loop here** | Ends an eligible clean paused tail and keeps completed results; it cannot resume afterward. |
| **Stop run** | Requests cancellation of an eligible queued or active candidate; confirm and wait for the observed outcome. |

A declared **Pause and ask me** condition reads **Waiting for your input**, with
what triggered it. Review the results before **Review resume**. You may enter
advice for later proposals (up to 4000 characters); it replaces earlier resume
advice. Once sent, the text locks so a retry uses the same request. A definite
pre-admission refusal lets you review and edit again; an unconfirmed result keeps
that UUID and advice. Edit only the offered advice or declared host-resource fields,
reviewing again when the page requires it. Resume does not edit the run's captured
source or dataset bindings.

If a shared host ledger asks for a resumed segment's resources, tick **Declare
host resources for the resumed segment**, enter them, then **Review resume** again.
A root that declared resources reuses them; changing a reviewed reservation needs
another review. End can be offered even when Resume is refused, but an active or
uncertain successor still blocks it. The page shows each recorded judge decision
with its reason. A request acknowledgement means recorded, not stopped or paused;
the receipt decides which action took effect.

**Stop run** is separate from the graceful boundary controls. For an active
candidate, confirmation warns that it cannot resume, produces no candidate result
and keeps files written so far. An in-flight model call may still be billed without
appearing in the token report. Wait for **Run stopped** or the actual final outcome;
there is no guaranteed wall-clock completion time. Failed, timed-out, stopped and
cancelled runs are not resumable pauses. Native chains have no console Stop/Resume controls.
Closing the page, tunnel or server does not cancel admitted work. Host reboot
recovery and public hosting are not supported by this console.

The token table groups provider reports by requested and served model. Known zero
stays zero; missing fields are **Unavailable**, with partial/stale and missing-row
labels retained. Reports can be missing, so this is not complete billing.
Preparation has no applicable token table. Native parent and continuation IDs show
the same cumulative usage: do not add them. Token reads do not revalidate scientific
results. Direct candidate runs without an operation UUID use the
[native Python reader](../candidate_worker/README.md).

**Activity and logs** contains private operator output, shown as written rather
than redacted; trusted plugins may print sensitive data. Failed operations may
name their failing phase or a cause from the log. Configured **Recorded examples**
are read-only candidate validation evidence, not live operations, training results,
scientific scores or billing records, and have no execution controls.
For request, refusal, polling and recovery details, use the
[Monitor contract](monitor-page-contract.md). Existing configurations need no
editor project to monitor known operations.

## Trial and Formal training

A Trial tuning round lets the planner explore; a Formal tuning round uses the
configured training scope and a separate evaluation scope. With
`force_formal_round=True` (the default), the last tuning round of **each
iteration** is forced Formal. With `max_rounds=1` there is no Trial round;
with `max_rounds=2` the first may be Trial and the second is Formal. Increasing
**Final iteration** repeats the loop; it does not add tuning rounds inside it.

If a one-tuning-round edit is refused because your Trial settings would never apply,
select **Train & tune**, open **Training settings**, and set **Tuning rounds per iteration**
to at least 2, or remove the Trial overrides if you intend to run only Formal.
The field's help explains the policy and shows its minimum of 1. When the server
refuses Trial overrides that cannot run, the review reminder says to check
**Tuning rounds per iteration** in **Training settings**. An unrelated invalid
setting does not trigger this reminder.

The framework's `formal_portion=0.1` uses 10% of the training scope. For example,
1,077 CSV training rows × 0.1 gives about 108 rows: **3 steps/epoch** with batch
size 32 and the incomplete batch dropped. Keeping that batch adds a step.
Formal does not mean full-data training. `formal_train_portion` can further
reduce the rows used each epoch; `formal_eval_portion` separately controls the
evaluation scope and defaults to 1.0.

New console templates declare `formal_portion=1.0` and `max_rounds=2` so small
user datasets are not silently reduced to 10% and Trial has an opportunity to
run. Review portions and budgets for larger datasets. In **Train & tune →
Training settings**, **Default** removes the template's explicit value:
Formal portion then returns to 0.1. Trial budgets and epoch ceilings only apply
to tuning rounds that actually run as Trial.

## Edit reusable training settings

Start from the [four-stage source example](../../../examples/workflow_declarations/reusable_training.py)
in your external project. Set its task references and output restriction for your
task; choose an installed planner strategy explicitly in the external LLM profile
(for example the native `tune.planner_strategy: native-timing-v1`). The example's
budgets and diagnostic settings are demonstration choices, not scientific defaults.

Select **fit / tuning** in Workflow. The small inspector edits **Trial/formal mode**
(`is_trial`), trial/formal budget minutes, epoch ceilings, portions and retention
flags. Keep **Trial/formal mode** on, as the templates and the command line do: with
it off, every tuning round uses single-file mode, which only a task with TIDMAD topology can
train in, so Run review refuses such a run for any other task before it calls a model.
Templates start with **Health checks** set to Block on failure and **Result
standing** set to Scientific: the task's blocking checks can invalidate a tuning round, and
Health-valid results count toward the run's best score. With Diagnostic, every
result is excluded from that score, which suits exploring only. Open **Training
settings** (collapsed, with the number of changed fields). **Default** removes the
key; **None** explicitly stores null where supported. Empty numbers block review;
zero is validated by the native owner. There is no seed setting here: each run gets
one recorded seed at launch. Epoch ceilings constrain native planning rather than
specifying final epochs. Outer candidate timeout remains seconds.

Review shows inherited values and supplied parameter rules. Edit advanced controls
and rules in Source; unrelated inspector changes preserve them. Review and Save,
then follow **Run** above to prepare the saved source, **Review prepared run** and
**Launch run**. Each capture
keeps its own settings; edits affect future captures.

External Health configuration files are not captured by reusable training.
Task-composed Health and native startup controls remain available. After completion,
inspect scores, Health and termination reason in the
[native outputs](../candidate_worker/README.md); completion means the tuner returned.
See the [contract](console-contract.md) for exact field semantics and qualification limits.
