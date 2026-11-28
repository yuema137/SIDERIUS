# Optional ordinary-file Editor

This contract owns the console Editor page: its draft, review and save surfaces,
API projection and browser qualification. The [console contract](console-contract.md)
owns the shared session and API security boundary; the
[authoring contract](../workflow_authoring/authoring-contract.md) owns exact-byte
source review/save, recovery and races.

`ConsoleConfig.editor_projects` defaults to an empty tuple. Each typed `Project`
selects `project_id`, explicit absolute `project_root`, `source_file` and
`recovery_directory`. Configuration check admits those resources inertly and
refuses recovery/output-root overlap. No source is required when selection is
absent. `CandidateConsole` retains only native operation policy; `editor.py`
constructs separate `WorkflowAuthoring` services and routes.

`/editor.html`, `/editor.js`, `/editor.css` and the editor modules named below are static assets (`app.py` serves an exact name map). The editor shares
the persistent shell and memory-only session with the operation monitor; its
source/review policy remains owned by `editor.js`. `GET /api/editor/projects`
returns configured IDs. `GET /api/editor/{project_id}` returns `SourceView`.
`POST /api/editor/{project_id}/review` validates `ReviewRequest`; `POST
/api/editor/{project_id}/save` validates `SaveRequest`. GET
`/api/editor/{project_id}/versions` returns `VersionList` and GET
`/versions/{index}?sha256=` returns read-only `VersionDetail` (see named versions
in the authoring contract); `editor-versions.js` renders the Save name field and
Version history panel and owns no record policy. History is a beginner surface
(`⋯` › Version history, red-team A-3): rows show name, time and Current; SHA-256,
the record path and the whole saved Python are advanced detail. **View** opens a row;
**Restore this version as a draft** (`#editor-history-restore`, not offered for the
current row or a row without kept bytes) hands its bytes to
`workflowEditor.restoreVersion`, an ordinary `source` review folded into the draft as
one undoable step: nothing is written until **Save version**, and Undo brings back the
replaced edits. It refuses, with a status sentence, while an invalid field draft,
typed Python text or a conflict is pending. A file without a console-saved row is
"Current file (not saved in the console yet)", never a saved version. The name field
refuses, as typed, invisible characters (the categories `NewVersionName` refuses) and
a name already in the loaded history (`#editor-version-problem`, Save disabled); no
other naming rule. Save error `version_record` means nothing was written (the
reviewed proposal is retained); the distinct `version_record_not_updated` means the
source was saved but its record was not, so `editor.js` adopts the returned saved
`current` view. `GET /api/editor/node-catalog`
and `POST /api/editor/{project_id}/nodes-draft` serve the node palette, and
`GET /api/editor/external-inputs` serves the inspector's input creation (projects
named `node-catalog` or `external-inputs`, like `projects`, are shadowed by the
fixed routes; the older single-node `node-draft` route remains for API clients). The existing console
Bearer token, origin, host and 256 KiB wire-body admission apply to every API
route. Browser requests select project IDs and never filesystem destinations.
The [authoring contract](../workflow_authoring/authoring-contract.md) owns source
limits, exact-byte review/save, mode preservation, recovery and race boundaries.
Domain conflicts return bounded current source/diagnostics and, on a stale
Review, the rendered pending proposal/diff. Unsupported-source and parser
failures do not execute selected Python. Unexpected filesystem failures report
an unavailable resource without forwarding exception text: on a read, "The
workflow file or its project folder is unavailable on disk"; on Save, "Not saved:
the project folder or its recovery copies could not be written". Typed open
refusals (`not_found`, `not_readable`, `limit`) and the Save refusal `read_only`
name the configured path (authoring contract).

Editor task/external fields and existing request/protocol argument choices use
the native declaration document and a typed projection of the existing catalog.
No JavaScript contract inventory or alternate graph schema is authoritative.
The circuit renders existing authored request/argument sockets and result outputs.
`editor-circuit.js` owns presentation/ephemeral gestures; `editor-circuit-geometry.js`
contains prototype-derived obstacle routing and display-only fallback layout.
Neither owns a graph, catalog, schema, request or execution engine. Type-compatible
rebinding uses exact existing server BindingChoices. Circuit and inspector call
one editor.js mutation; dragging writes positions through that same draft owner.
Bindings/profile/options are not inferred from card order or geometry. Request
protocols display inside their actual consumer, not as extra nodes: a protocol
node's card carries a `.circuit-adapter` chip ("Mapping: <protocol id>", coloured by
the protocol's output contract) below its output row, where upward port tooltips
(which take no pointer events) cannot cover it, that expands, per card and remembered across
re-renders of the same graph, into one row per inventory argument
(`<source> → <argument>` with the socket contract) and the native owner function
that maps them into `protocol_mapping.output_contract`. External-request nodes have
no chip.

Port legibility is presentation keyed on the server-sent contract id
(`editor-contract-presentation.js`, styles in `editor-contract-presentation.css`).
Names, descriptions and kinds are not owned by the browser: every projected
contract object carries `name`, `description` and `kind` from the single server
owner ([contract schema names](../../workflows/definition/contract-names.md)),
and the module learns them from those objects. Its table gives each catalog
contract only a colour token
(`--contract-<colour>`, defined for both themes) and a socket shape (`circle` for
`<capability>.input`, `square` for `<capability>.output`, `diamond` for
`optional.*`, `capsule` for other contracts); a unit census binds the table to
`CONTRACTS` and requires distinct (colour, shape) pairs. An id missing
from the table (a newer server catalog) gets a stable hash-derived token, and an
id without a server name shows id-derived words. A name names the schema only;
each canvas socket carries a direction arrow (before an input's label, after an
output's; `data-contract-direction` `receives`/`sends`, accessible name and
tooltip prefixed "Receives <name>." / "Sends <name>."), and the legend note explains
both arrows; each legend row's tooltip is the type's server description (rows stay one line). Port
pills show the readable name (the id stays in the tooltip), wires take the colour of
the result they carry, required inputs and outputs have filled sockets and optional
inputs hollow ones, and a closed "Connector types (N)" legend (two-column popover) lists the contracts present
in the opened graph. The table never decides compatibility. Connection preview
reads only the server's `port_inventory` choices: hovering an output highlights
offered inputs and dims the rest without selecting; pressing an output and releasing
over an input binds exactly as output-then-input clicks do. A refused or dimmed
input states (spec K10) `Can't connect: <source module> sends <name>; this input
receives <name>.`, or that the source module is not offered for this input although
both contracts match; a refused drop also shows that sentence anchored under the
input (`.circuit-anchor-note`, removed by the next gesture or render).
External source chips remain inspector bindings. Omitted optional ports and argument
creation/deletion are not graphical controls in this slice.

The node palette (`editor-palette.js`, `editor-palette.css`; presentation only,
`editor.js` owns the draft) is the docked rail of the editor workspace
(`.editor-workspace` in `editor.css`: `--rail-width`, own scroll, sized with the
`theme.css` layout tokens) so a drag source and the canvas share the screen; under
900px it collapses to a drawer opened
by its "Modules" toggle. Entries are focusable `div[role=button]` (click,
Enter or Space; `aria-disabled` while inactive) carrying a prefixed `text/plain`
drag payload. It lists
`GET /api/editor/node-catalog` entries (fetched once per connection, only while the
Workflow view is shown; other pages never request it) as a compact, aligned stack
of one uniform-height collapsed `details.palette-category` row per capability (icon,
display name from `editorCapabilityPresentation.label` on one line with
ellipsis and a full-title tooltip, a dot marker with accessible text and tooltip for
"Start here" on `guide.chain[0]` / "Optional context" on `guide.context`; no
step-number badge, the stack is already in stage order) in `guide` stage order, with a text search (matching rows open). Above the
stack a one-sentence start guide renders `guide.chain` (emphasised while the canvas
has no card) with a "Using this list" disclosure naming `guide.context` (the header
Help opens the tour; there is no second, look-alike help entry). Expanding a row (accordion, open state kept across re-renders) shows the
server description, the sent type, connects-from/to and one addable `.palette-entry`
per route with contract chips: "→ <name>" for each received (required) type and
"<name> →" for the sent type (`data-direction` receives/sends, accessible text
"receives"/"sends"; optional ones counted). Type names, colour and shape come from
`editor-contract-presentation.js` `describe()`, which learns the server contract `name`
(owner `workflows/definition/contract_names.py`) from the catalog contract objects. Hover or keyboard focus on a route shows
one shared `#palette-popover` (`role=tooltip`, `aria-describedby`; Escape, blur or
leaving dismisses it): description, request route, every received argument with
type, required/optional and origin (`produced_by` capabilities or external input),
the sent type and connects-from/to. While shown, canvas ports get
`palette-compatible` when an output carries a contract the route reads from another
capability or an input's socket contract equals the route's output contract
(presentation only; binding still uses server `port_inventory` choices). The
presentation lives in `editor-palette-guidance.js`. The palette adds one by click (placed right of the existing cards) or by dragging an entry
onto the canvas (dropped at that world position). It proposes an unused instance
id (`<capability>`, `<capability>2`, ...). Pending nodes are the unified draft's
`nodes` list and new external inputs its `externals` list (`editor-node-drafts.js`,
`window.editorNodeDrafts`, holds their projection and list edits; `editorDraft.proposal`
turns them into one `node_drafts` proposal on `anchor.source`, see the authoring
contract). Any number of nodes may be pending beside moves, wiring, inspector,
reference and loop edits; everything is part of the dirty flag, undo/redo and Discard.
Every card, pending or saved, can be moved at any time. Moving only pending cards
records only their positions, so the review stays a byte-preserving insertion. The
canvas and Selection draw the edited document plus pending nodes. Ports come from
`POST …/nodes-draft`, which covers the whole projected graph; its choices include
pending results and new inputs. `editor.js` caches views by `editorNodeDrafts.key`
(layout excluded, so moves never re-inspect) and reuses the last view while checking.
Unbound required inputs show red (P2) and are wired with the ordinary
canvas/inspector gestures, saved -> pending and pending -> pending included. While
anything is pending, Review is disabled until the current view is `complete`. The
binding-only `…/draft` inspection is then not used, because `nodes-draft` also
applies the binding patches. Removing a pending node ("Cancel new node" for the
newest, Delete, context menu or Selection) is an undoable draft operation and sends
no request. Sockets that read it are disconnected (pending) or return to their saved
source (patches); the status line names them. Removing a *saved* node still needs a
draft with no structured edits over its anchor. A successful `node_drafts` or
`remove_node` review becomes the draft's new anchor (one undo step, like a reviewed
Source edit).

Inspector input creation (`editor-external-inputs.js`, `editor-external-inputs.css`).
Under each unbound socket whose contract `GET /api/editor/external-inputs` lists,
Selection shows one line: the contract name (`editorContractPresentation.describe`,
the `contract_names.py` owner), the server `summary`, and whether
existing inputs of that contract are offered in the select above. A collapsed
"Create external input…" form asks for an input id (suggested `<node>_<argument>`,
de-duplicated). In a version 1 document it also asks for the project-relative file
path; the path is never prefilled, only an `e.g. inputs/<id>.json` placeholder. A
reusable (schema 2) document never offers a file (red-team SEC-6: reusable preparation
accepts only managed inputs): a `managed` contract creates a `managed_candidate`
binding with no path, and a contract without a managed form shows the form disabled
with that reason. "Create and connect" validates the id (identifier, unused) and, for
a file input, a non-empty path. It then adds the binding to the draft's
`externals` and connects the socket as one undoable operation ("Create input …").
The server validates the result.
Deletion is offered by Delete/Backspace on a focused module heading (a mouse click
focuses the clicked heading after the select re-render, so click-then-Delete works),
its context menu ("Delete module") and the trash icon in the Selection header
(`aria-label` `Delete <id>`). It always succeeds in the draft with no confirmation
(`removed` in the node-drafts proposal); readers become "not connected" problems and
Undo restores everything. Problems name only modules that remain: the server reports
removal, remaining-reader and pending-module problems together, an emptied canvas has
the single problem `workflow_empty` ("add at least one module"), and
`loop_feedback_missing` stays while either loop endpoint is deleted, even after new
modules are added. The browser also drops located problems whose module is no longer
displayed and re-diagnoses from a cached inspection on every edit; the Research loop
section shows `#editor-loop-broken` (only Remove research loop) instead of
stop-condition edits while the loop points at a deleted module.
Required and bound inputs always render as card rows; optional unbound inputs fold
into one `.circuit-optional` disclosure per card ("N optional inputs"), expandable
and remembered across re-renders of the same graph. While an output is pending,
the summary is highlighted when a folded input is type-compatible.

Canvas view state (zoom, scroll, expanded optional rows) is owned by
`editor-circuit.js`, keyed by project and node IDs, and never reaches a document:
viewing sends no request and cannot change saved bytes. The canvas is a CSS
`transform: scale()` of the world, with positions kept in document pixels
(drags divide screen deltas by the zoom). On opening a graph it fits once
(`editorCircuitGeometry.fitScale` with the canvas's 75% floor; manual zoom reaches
40%); oversized graphs scroll with selected/first-module framing as specified in the
[shared Workflow layout](console-contract.md#workflow-page-bar-save-step-and-canvas-controls).
The toolbar offers Fit to view, zoom out/in, Actual size, Check
the loop and Tidy up (the one layout tool; the former display-only Arrange view was
removed because a drag in it saved the arranged layout, red-team A-1). The canvas
grows with its zoomed content up to `clamp(420px, 100vh - 200px, 860px)`, shows edge
shadows toward unseen content, and a note states how many modules are partly outside
the view. Overlapping saved cards (`geometry.overlaps`) and unrouteable wires are
reported with Tidy up (undoable) as the way out.

The workflow-level Research loop panel (`editor-loop-controls.js`, view only;
`editor.js` owns the draft) shows "No research loop declared" with an Add action
enabled only when the server returned `loop_template`, or the declared loop as one
fieldset per facet: Iteration limit (`final_iteration`, whole number ≥ 1; invalid
or empty values stay local and block Review) and Feedback (paper capability labels
from `editorCapabilityPresentation.label`, read-only endpoints). Remove deletes the
loop. Loop-only edits review as `LoopProposal` on the draft's anchor source; with
other draft edits pending, the document or draft proposal carries them. A third
fieldset, Stop conditions, adds/removes at most one `metric_threshold` (metric id
text plus threshold; the editor does not know the task metric), one
`no_improvement` (`completed_bodies`, labeled **Completed iterations without improvement**) and one `judge` (B2-5: `criterion` text,
`min_completed_bodies` (labeled **First judged after iterations**), `on_failure` fail/continue; exactly `JudgeStop`'s declared
fields). The judge route and `max_judge_calls` are operator-owned
(`WorkflowLLMConfig.judge`) and are not authored here; the row says so. The capture
review summary states a judge as "a language-model judge decides to stop ("…"), first
after N completed iterations; a failed judge call …". The capture launch review refuses a judge the captured
model settings cannot run, before any launch (409 `judge_route`, the owner's own
message forwarded): `reusable_candidate.admit_captured_judge_route` calls the worker's
`candidate_worker.loop_judge.admit_judge_route` with the reviewed loop and the request's
captured `llm_config` file (digest-checked; default settings when none, as the worker
loads them), so a missing `judge.stop` route, a missing `max_judge_calls`, or a static
call bound above it is named at review, not at worker start. All stop-condition
UI logic lives in `editor-loop-controls.js`, mutating the draft loop through one
`edit` action from `editor.js`. Empty, padded, non-finite or non-integer values
stay local in the loop draft state (`loopDrafts`, separate from training drafts)
and block Review and circuit edits exactly as an invalid limit does. Cross-field
rules (one per kind, `completed_bodies < final_iteration`) are the declaration's:
a refused loop review reads "Review refused the research loop: …" with the
diagnostic `field_path`. Loop edits patch exact source values; untouched literals
retain their original bytes, including in hand-formatted sources (see the authoring
contract). The panel
does not draw a back-edge or annotate cards, and it shares the source-dirty,
conflict and saving fences of the unified draft. Capture review (`ReusableCaptureReview.loop`)
reports the executed request's authored loop, refusing a request loop that differs
from the captured declaration, and the launch summary states "up to N iterations"
or "none (one workflow iteration)", followed by "stops early when …" for each declared
stop condition.

The Selection inspector groups one node's parameters (`editor-node-parameters.js`,
view only; `editor.js` owns every mutation): **Inputs** (one binding select per
socket, required/optional and bound state in its label; a required unbound one is
marked `.field-problem`), **Training settings** on a tuning node (a
`#editor-training-settings` disclosure, collapsed by default (an opened one stays
open across re-renders) with summary `Training settings · N of M changed`, listing every
`TrainingInspector` control with its mode select (`Default` / `Set value` / `None`),
value, a per-field reset icon (`[data-training-reset]`, shown and enabled only when the
field is changed) that removes the authored key, a `Default` / `Modified` / `Changed, not
saved` badge against the native default and the loaded source, an invalid-number
message under the field (`.field-error`), and inline help from `TrainingControl.help`;
the schema default / native preview, epoch-ceiling prose, output restriction and
parameter-rules JSON are advanced detail), **Loop and stop settings**
on a feedback endpoint (a summary and a button to the workflow-level Research loop
panel) and **Model hyperparameters** on a tuning node (read-only: they are owned
by the task manifest, shown as `definition.task.manifest` and any task binding;
no control edits them). A card whose server inventory has a required unbound input
gets `.has-required-unbound` and a small `.circuit-problem-badge` count; the soft red
ring is on the unconnected socket itself.
For a refused one-tuning-round review, `editorNodeParameters.reviewHint` appends
the native `max_rounds` help description and names **Tuning rounds per iteration**
in **Training settings**. It applies only when HTTP 422 carries the native
`trial_override_schedule` error code, directly or in a source diagnostic. The
native `validate_trial_override_schedule` validator owns this refusal identity;
`workflows.definition.source.validation_code` allowlists it for both boundaries.
All other validation types map to `validation`; messages remain fixed and no
input/context or arbitrary error type is forwarded. The browser does not inspect
`max_rounds` to infer the cause. Conflict, authentication, unrelated invalid
settings and source syntax errors do not earn this reminder. Loop reviews
retain their existing loop-specific guidance. Native error redaction is unchanged.
`tests/browser/editor_max_rounds_help.mjs` exercises schema help/minimum projection,
the refused one-round edit and successful correction to two with a preserved Trial
override; neither review writes the source or launches training.
`#editor-problems` (`editor-problems.js`, beside Review) lists "N problems" from
server diagnostics only: draft `problems` (`DraftProblem`) and source diagnostics
(`SourceDiagnostic`). It is hidden when empty. A located item selects its node and
focuses the inspector select for `field` (and marks the canvas input
`.problem-focus`); an unlocated item opens Advanced source at its line. The
list never enables Review: Review remains disabled for an incomplete draft.
Witness: `tests/browser/required_defaults.mjs`.

Unified draft (`editor-draft.js`, `window.editorDraft`; `editor.js` delegates).
Wiring, disconnection, layout moves, inspector, training, research-loop edits and
pending palette nodes and new external inputs are operations on one draft state
`{document, bindings, anchor, nodes, externals, training, loopTemplate}`: `document` is the edited authored document, `bindings` are
`BindingPatch` values relative to `anchor.inventory`, and `anchor` is the last
server projection the draft starts from (`{source, document, inventory}` of the
loaded source, or of a reviewed Source/task-reference update). There is no edit
mode: any mix accumulates, with one dirty flag (`workflowEditor.state.dirty`,
true while the draft identity `{document, bindings, anchor.source, nodes, externals}` differs from
the loaded state, or while Source text is dirty). Review selects the existing
typed proposal from the draft: pending nodes or new inputs → `NodeDraftsProposal`
on `anchor.source`, which carries `document` only when the saved content was edited
and the binding patches (see the node palette below); patches present → `DraftProposal` whose
`base_document` is the edited document (layout and inspector edits travel with
the patches); otherwise document changes outside the loop → `DocumentProposal`;
loop-only changes → `LoopProposal` on `anchor.source`; no change →
`SourceProposal(anchor.source)`. Dirty Source text reviews as `SourceProposal`;
its reviewed projection becomes the new anchor as one history step. Binding
inspection (`POST …/draft`, read-only) belongs to the current patch set: layout
or inspector edits keep it, any patch change (including undo/redo) re-inspects (a binding edit that returns
to the loaded bindings inspects nothing and clears the previous problems list),
and Review stays disabled until the current patch set inspects `complete`. A
no-op input event is not an edit. The server API is unchanged.
Training-settings actions from `editor-node-parameters.js` (value, mode, per-field
Reset) are draft operations too: typing in one field coalesces, each Reset is its
own undo step, and undo/redo re-render the badges from the restored document.
History: every operation records one undo step (consecutive typing in one field
coalesces, limit 200). **Undo**/**Redo** buttons and Ctrl/Cmd+Z,
Ctrl/Cmd+Shift+Z, Ctrl/Cmd+Y (outside text controls, Workflow view only, and never
while a `dialog[open]` exists or a `[role=dialog]` / `[popover]` element holds focus,
red-team A-4) restore
earlier states and invalidate any review. **Revert to saved** (`#editor-discard-draft`,
visible label beside its icon, red-team A-5) restores the loaded
state without reading disk and is itself undoable, including dirty Source text:
the discard step carries the typed text (`sourceText`) and Undo restores it as
dirty Source text (invalid training/loop field text is not kept). While typed Source
text (dirty, or checked from typed text) is pending and advanced tools are off,
`#editor-hidden-source` says "You have unsaved Python edits from advanced mode" with
Show (turns advanced tools on and focuses the source) and Revert to saved, and the Save step
says it writes the typed Python text (red-team A-2). **Reload from
disk** (`#editor-refresh`, advanced; and `#editor-discard` on the conflict card) is the
only action that re-reads the file; the toolbar one asks first when dirty. Undo/Redo are disabled while Source
text is dirty or an invalid training/loop field draft is pending (Ctrl/Cmd+Z
then reports why and keeps the typed text); Undo/Redo/Discard are disabled
during Save and while a conflict is shown (the conflict panel's own
**Reload from disk** / **Reapply my changes onto latest** apply). Rebase stays disabled while binding patches are pending;
it makes the current disk version Discard's target and restarts history there.
Structured edits are re-applied onto the disk projection by a three-way merge
(`editorDraft.reapply`, ancestor = the previous base document; arrays merge by
`id`/`node`/`name`; where both sides changed one value the draft's value wins
and the status names the paths), so later proposals keep the disk change.
Pending Source text (dirty, or reviewed into the anchor) is a whole-file
proposal and is kept unchanged; the status states that it does not include the
disk change. A dirty draft prefixes the
page title with `* `, shows an "Unsaved changes" badge in the Workflow heading and
arms the `beforeunload` guard. Save still writes exactly the reviewed bytes and
resets history to the saved state.

Socket/drag gestures send no review or save requests. Source editing, disconnection, conflict,
saving and invalid training/loop drafts gate mutations (invalid drafts do not block
capability selection, which is navigation); stale rendered projections
cannot mutate a replacement document. Required whole-declaration checks remain
Review/Save, with execution-profile/alias admission owned by separate native
preparation. Type-compatible highlights do not claim runtime compatibility. Existing
unrouteable/overlapping layouts retain every binding in the textual connection list.
Stored positions remain exact. Nodes without one get a display-only fallback placed
right of every stored card (card size is measured from the rendered cards), so a
partial code-authored set never overlaps. `placeCards` reuses `geometry.place` after
card border-box size changes (including hidden-to-visible transitions, optional
inputs and mapping expansion). Observers disconnect from replaced cards; pointer
drags keep ownership of their live coordinates. The visible viewport remeasures
before pending Fit chooses a scale. This updates fallback display coordinates and
wire geometry only: stored positions, draft state and source bytes are unchanged.
Advanced mapping details are present for every protocol-backed card; they do not
indicate an incompatible advice connection. A pointer drag and Alt + arrows call the
same move: it records every displayed position, the moved one updated, so the next
open shows the same layout; a save without a move keeps positions unchanged.
Keyboard buttons share pointer actions; Escape/right-click cancels a pending wire.
Card headings, palette, loop, run and result views use one sentence-case display
name per capability (`Interpret results`, `Literature review`, `Propose model`,
`Implement`, `Validate`, `Train & tune`; the paper figure's stages in plain words)
from `editor-capability-presentation.js`, their single owner;
a unit census binds that table to the catalog and all graph evidence capabilities
(including adaptor: `Combine/select`, with generic styling). Shared semantic theme
tokens own colors.

Source/form/base changes invalidate Review. Unreviewed inspector edits disable
the source textarea until Review synchronizes the rendered proposal, preventing
a stale source buffer from silently replacing form changes. Source edits disable
the stale inspector until successful Review projects the source. Explicit project
selection clears prior source, graph, conflict and actionable controls before
loading; reconnect retains pending drafts and reviewed bytes. Failed loads cannot
adopt an old project conflict.
Async replies are fenced by selected project and local edit generation; Save sends exact reviewed bytes/hash.
Conflict handling preserves the pending proposal and requires explicit discard
or new-base selection followed by review. The conflict card (red-team S-5) states
in one sentence that the workflow was saved from another tab or changed on disk
(with the time noticed) and that unsaved changes are kept; **What changed on disk**
is a unified line diff (`editor-save-outcome.js` `lineDiff`, three context lines)
from the version the page opened to the file now; **Your unsaved changes** lists
binding/node drafts or a line diff of the proposal; the whole current file is
advanced detail.

Save outcomes (`editor-save-outcome.js`, red-team S-2..S-4) are one plain
sentence each. A 4xx refusal wrote nothing: "Not saved: …" with the refusal's own
reason (busy, read-only file, version name, filesystem, task sources …), and the
checked proposal and open Save step stay ready for another try (a `proposal` hash
refusal drops the check). A 5xx, an unreadable reply or no reply leaves the outcome
unknown: the editor re-reads the file and reports "Saved (confirmed from disk)" when
it holds the checked bytes, "Not saved: … The file on disk is unchanged" when it
holds the base, and the conflict card otherwise. A save whose follow-up reload
fails reports "Saved as "<name>". Reloading the file afterwards failed: …" and
adopts the checked review projection as the saved state, so the next save is no
false conflict; a save conflict whose disk bytes equal the checked bytes is adopted
as already saved. When the review's `removed_comments` is non-empty, the Save step
(`#editor-save-comments`, beginner view) says "Saving rewrites the file: N comment(s)
will be removed (…)", also after **Reapply my changes onto latest** (red-team S-1).
A server check of a binding or node draft that fails (e.g. a non-JSON 5xx) puts
that draft state in `check failed` with **Check again** (`#editor-check-again`)
instead of "checking" forever; the failed state is not re-sent automatically, and
any edit (a new draft key) is checked as usual (red-team E-5). Status sentences are
plain: "Opened <project>.", "Checked. Name the version, then save.", "Saved as
"<name>".", "Reverted to the saved version. Undo brings your changes back.", and
"Can't open <project>: <reason and path>." Source/labels/diffs render as text.

The editor source owner only reviews/saves files. The New run controller uses
the [saved-source preparation adapter](console-contract.md#saved-declaration-candidate-runs);
declaration saves establish neither scientific readiness nor immutable runtime closure. Editor
source inspection never opens referenced resources.

Qualification: targeted `tests/unit/tools/test_workflow_authoring.py` and
`tests/unit/tools/candidate_console/test_editor.py`; real browser:

```bash
EDITOR_PYTHON="$PWD/.venv/bin/python" \
CONSOLE_PLAYWRIGHT_MODULE=/absolute/installed/playwright \
CONSOLE_BROWSER_EXECUTABLE=/absolute/installed/chromium \
node tests/browser/workflow_editor.mjs
```

`tests/browser/capability_layout.mjs` (same variables) opens a five-node authored
loop and checks paper headings, no generic card, pairwise-disjoint cards in light
and dark themes, and full-layout persistence for pointer and keyboard moves;
`tests/browser/circuit_geometry.mjs` checks fallback placement, fit-scale bounds
and overlap detection without a browser. `tests/browser/editor_canvas_fit.mjs`
(same variables) checks at 1440x900 that all five cards are in view after
fit-on-open, that view controls send nothing and keep bytes, folded optional
inputs, the disjoint fully wired interpretation fixture, Tidy up and Undo on an
overlapping layout, zoomed drag arithmetic and a non-empty task panel. `tests/browser/port_legibility.mjs` (same variables) opens the
eight-node families fixture and checks one distinct colour+shape token and readable
pill name per contract, filled/hollow sockets, wire colour, the legend, hover
preview (highlight/dim without selecting), the two-contract refusal, the mapping
chip's field rows and drag-to-connect, without writing the source.
`tests/browser/node_palette.mjs` (same variables; unit owner
`tests/unit/tools/test_workflow_node_edits.py`) checks palette categories/search,
click and drag add, the incomplete-draft Review gate with no disk write, binding the
new node, review/save keeping author comments, drag source and canvas centre both
in view before the drag, refused removal of a node others
read (Delete key), the context menu, byte-identical inspector removal of the added
node, Discard and Undo of a pending dragged node, and cancelling it.
`tests/browser/free_node_drafts.mjs` (same fixture; unit owner
`tests/unit/tools/test_workflow_node_drafts.py`) adds two pending nodes and moves
both (pointer and Alt+Arrow). It wires saved -> pending and pending -> pending,
explains and creates the missing `storage` input in Selection (empty path refused,
undo/redo), and reuses it from the second node's select. It checks that Review stays
blocked while incomplete, then reviews one `node_drafts` proposal with
`document: null` and only inserted lines and saves it with author comments kept.
`tests/browser/palette_guidance.mjs` (same variables and fixture) checks the
stage-ordered compact stack (aligned, touching rows, badges, start guide), accordion
details and typed route chips with receive/send arrows, hover and keyboard popover
content, compatible-port highlighting and its removal, Escape, light/dark text
contrast >= 4.5:1, the narrow drawer, and that nothing is posted or written.

Templates and advice (`editor-templates.js`, `editor-advice.js`,
`editor-templates.css`; server contract in
`tools/workflow_authoring/authoring-contract.md`): the gallery opens from the canvas
header **Templates** button (`#editor-template-open`), the empty-canvas primary action
(`#workflow-start-template`), Home **Start from a template** and the page-bar `⋯` menu
(`window.editorTemplates.open()`). Its dialog (`min(1200px, 96vw)`) lists compact
cards (icon, title, one sentence) in a 260 px left column (at <= 900 px viewport: wrapping
rows above the detail), first **Blank workflow** (`data-template="blank"`: changes
nothing, closes the dialog and focuses the module search), then the server templates;
the detail shows the graph preview of the chosen one and loop details collapsed, before
**Use template** (`#editor-template-import`). The preview is presentation only: it takes
the step order from the server positions (which the canvas keeps unchanged) and folds
it client-side (`foldedLayout`) into a 1100-unit-wide viewBox of aspect 2:1 to 2.6:1.
Up to three steps form one row; longer chains fold into two rows in snake order (the
second row right to left, its last step under the first), so the loop from the last
step back to the first closes the ring along the left column. Edges run between card
borders; a same-row edge that would pass through a card arcs outside the row instead.
The loop label sits in a gap of the dashed loop line (below the line when the line is
not vertical). The svg's inline `min-width` keeps labels at >= 13.5 CSS px; the
`.template-preview` frame would scroll horizontally only below that width. Use calls `window.workflowEditor.importSource(source,
label)` inside `editorPageBar.quietly(...)`, which runs the ordinary source check
without opening the save step; the result folds into the draft as one undoable step
and Save is still required. Typed Advanced source is not a draft state, so while it is
unsaved **Use template** is disabled and `importSource` itself refuses ("Save or revert
your typed Python text first, then use a template."), as restoring a version does;
Quick start's import goes through the same path. Afterwards `editorAdvice.focusFirst()` selects the first
canvas module whose capability has an advice target and focuses its advice field. The node inspector calls `window.editorAdvice.render` directly
after the node heading, so "Your advice to the agents" (multi-line, help,
example placeholder, and under it `.advice-privacy`: "Advice is sent to the model
provider and kept in version history; don't paste secrets.", red-team SEC-2) is its
first input; edits are draft document edits with one
coalesced undo step per node, disabled while a palette node is pending.
`tests/browser/scenario_template_parameters.mjs` (import refused over typed source,
import loop, edit a training parameter, review, save) and `tests/browser/scenario_template_advice.mjs` (import
the advice loop, write advice, review, save; contrast warning on the plain loop;
documents the B6-blocked three-review aggregation scenario) use the same variables;
`tests/browser/template_preview_legibility.mjs` checks every template preview at 1920,
1280 and 900 px, light and dark: no horizontal overflow of the dialog or the preview
frame, frame and **Use template** inside the dialog, aspect 2:1 to 2.6:1, all marks
inside the viewBox, no edge through a foreign card, no edge or loop path through the
loop label, and labels >= 15 CSS px from 1280 px (>= 13 at 900).

The browser test launches a temporary real API/project on its own ephemeral port
and closes it; no provider, GPU or native operation runs. Existing browser
qualification for operations remains separately owned.

