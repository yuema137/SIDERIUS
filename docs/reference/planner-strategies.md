# Planner strategy providers

Status: issue #372 implementation and targeted offline verification complete.
The experiment-owned package records the controlled TESS comparison and scoped
paper prompt checks. These do not claim full historical scientific replay.

## Ownership and selection

The framework owns execution constraints, timing-fact transport, provider
loading, and run identity checks. The experiment repository owns historical
search strategies and their default declarations. Providers supply planner
prompts; they do not alter scoring, parameter validation, execution, or the
reflector.

`LLMBridge.plan(planner_strategy=...)`, `HyperparamTuningInput.planner_strategy`,
and `WorkflowLLMConfig.tune.planner_strategy` select the same provider. The
standalone tuner exposes `--planner_strategy`. Workflow callers use their
`--llm_config` JSON; selection travels through `local_validated_model`.

- `native-timing-v1` explicitly selects the framework's timing-aware renderer.
- Other explicit names resolve through installed Python entry points in
  `siderius.planner_strategies`.
- Omission resolves exactly one entry point in
  `siderius.planner_strategy_defaults`. There is no inferred scientific default.
- Missing or ambiguous providers refuse before the planner request. Discovery
  never downloads or installs anything. Install the experiment's declared
  compatibility distribution, or explicitly select an available provider.

An explicit selection bypasses default discovery. The default is a deployment
choice, not an inference from task names or prior scores. Providers are trusted
installed Python code, with the same trust requirements as other task plugins.
The framework's `configs/llm/*.json` profiles, the automatic profile from
`WorkflowLLMConfig.default()` (used when `--llm_config` and `--llm_model` are
omitted) and the deprecated `--llm_model` profile from
`WorkflowLLMConfig.uniform()` explicitly select `native-timing-v1`; they do not require an installed
experiment package. `test_economical_defaults.py` resolves every shipped
profile with no installed entry points. Omission therefore applies only to an
explicit configuration file, CLI call or direct API call that leaves the field
unset.

## Provider interface

An entry point is a zero-argument factory returning
`agent.planner_strategy.PlannerStrategy`. Its fields are:

| Field | Contract |
| --- | --- |
| `identity` | `PlannerStrategyIdentity`: provider name, version and content SHA-256 |
| `system_template` | Planner system template using the existing task substitution tokens |
| `user_renderer` | Callable accepting the planner rendering keyword arguments and returning text |
| `uses_timing_context` | Whether the renderer accepts the new `timing_context` keyword |
| `task_renderer` | Optional transformation of task description using supplied timing context |
| `system_renderer` | Optional `(system_template, TunerTaskRender) -> str` transformation before shared fact substitution |
| `config_manual_renderer` | Optional `(dict[str, Any]) -> str` renderer for the configuration-manual section; receives a deep copy |

The compatibility provider uses `task_renderer` to preserve the original
agent-owned Formal appendix. It must not add the new timing section and claim
byte-compatible historical prompts. The reflector continues on its existing
path. The compatibility provider also uses `system_renderer` to render its
archived conditional loss strategy from the supplied task facts. Its archived
helper is owned and fingerprinted by exp; the framework supplies only native
loss eligibility text and does not carry legacy search or recovery advice.
The bridge calls the provider transformation before substituting task/metric
facts; a non-string result refuses before the provider request.

Configuration manuals normally render as `json.dumps(manual, indent=2)`.
An explicit experiment provider can preserve a qualified historical manual
through `config_manual_renderer`; the bridge retains section ordering and
headings. The hook runs only for a nonempty supplied manual. It does not change
the schema used to validate or execute a plan. Qualification of accepted input
schemas and historical text belongs to the provider, which must fingerprint
its evidence assets as well as its code. Unrecognized schemas should refuse
rather than silently discard new configuration facts. Provider exceptions and
non-string results stop before a model request. No manual is inferred when a
direct caller omits it.

Providers fingerprint their implementation and helper sources. The framework
adds `assembly_sha256` for the shared planner assembly and rendering source
files. Fingerprints use labelled bytes rather than installation paths. The
assembly hash is deliberately conservative: some neighboring rendering edits
can require a new workspace even when a particular prompt would be unchanged.
The assembly hash covers `llm_bridge.py`, `llm_settings.py`, `prompts.py`, the
provider loader, the `llm_transport` package, `timing_attribution.py`, and the
tuner prompt-template directory. Planner body rendering also binds
`prompt_templates/numeric.py` for numeric evidence/budget presentation and
`prompt_templates/proposal/__init__.py` for the selected
`render_custom_loss_inventory` / `_render_loss_metadata` path. The entire latter
module is hashed conservatively: an edit to another proposal function in that
same file also changes planner assembly identity. Its unrelated package imports,
including native-training rendering, are not recursively added by this binding.
No numeric formatting, inventory eligibility or prompt text changes accompany
these source-coverage additions.

`tests/unit/agent/test_planner_body_source_coverage.py` derives these selected
body roots from the native budget formatter call chain and the local import/call
in `LLMBridge.plan`. It requires their runtime function source owners and
referenced first-party function globals/nonlocals in the actual digest payload,
unwrapping decorators. This detects extraction into an unhashed named function;
it does not recurse classes/input-model properties, module-attribute calls or
arbitrary dynamic dispatch. Provider-free request tests cover absent and precise
budgets plus absent, empty, unavailable and populated resolved inventories.
The renderer consumes the supplied inventory without re-reading its registry.

The appended planner preamble also binds
`prompt_templates/constraints.py`, `prompt_templates/evaluation.py`,
`prompt_rendering.py`, `schemas/constraint_disclosure.py`, `evaluation_context.py`
and these direct evaluation interface owners: `evaluation_component_rendering.py`,
`evaluation_metric.py`, `evaluation_spec.py`, `evaluation_validation.py` and
`metric_order.py` in `execute_tools`. Existing source labels stay agent-relative;
the sibling package uses explicit `../execute_tools/` labels. All labels are
checkout-independent, never absolute installation paths.

`tests/unit/agent/test_planner_preamble_source_coverage.py` derives its root from
the constraint appender actually called by `LLMBridge.plan`. It follows imports
inside `prompt_templates` and requires every direct first-party dependency as a
hashed one-hop leaf. It captures the actual planner digest payload, so removing
a member or extracting an unhashed template helper fails. Leaf dependencies are
not recursively followed. This bounded guard does not certify every other
planner rendering path or the complete Python dependency closure. The assembly
does not cover upstream timing-fact producers or every schema/default dependency. Use
the exact qualified infra revision as well; this hash is not a full-framework
reproducibility fingerprint. These hashes do not replace pinned environment dependencies, task composition
identity, or archived final prompts. Installed code must remain immutable while
its process is running; hot reloading is unsupported.

## Run and resume contract

Startup records the resolved identity as the canonical
`planner_strategy_identity` field in `run_invariants_lock.json`. Workflow
preflight, workflow execution and the standalone tuner resolve their declared
selection. The tuner also passes the startup identity to `LLMBridge.plan` as
`expected_planner_strategy`; mismatch refuses before its provider call.

A previous lock without this field remains readable as historical evidence.
It does not authorize a pinned run in that workspace. The ordinary invariant
comparison refuses the missing-versus-present identity without modifying the
old lock. A changed provider digest or shared assembly digest likewise refuses
resume. No implicit lock upgrade is performed.

Adding previously omitted rendering sources intentionally changes
`assembly_sha256` once, while native `content_sha256`, prompt text, legal
configuration and serialization remain unchanged. Both native and installed
strategies receive the new shared assembly identity. Reusing the previous
`expected_planner_strategy` refuses before `LLMBridge.generate`; an old
`planner_strategy_identity` run lock likewise refuses without being rewritten.
Installed planner strategies have no generic `qualified_assemblies` admission
list: installation alone neither preserves an old expected identity nor proves
historical qualification. Prompt profiles have their own independent source and
composition checks. Preserve the historical source/provider/profile pair and
archived prompts; explicitly qualify any new experiment-owned pair before using
a fresh workspace. No replay or qualification bypass is introduced.

Migration must use a new workspace and an independently verified experiment
migration record. Retain the original workspace, receipts and revision pins.
Missing provenance is not replaced with the installation default. An
unverified historical run remains on its original infra revision. The migration
export/import procedure and all historical bindings remain qualification work;
there is no automatic migration command in this change yet.

Direct bridge callers may omit `expected_planner_strategy`; they then have no
workspace resume guarantee. They may omit `timing_context`; the native renderer
explicitly reports incomplete constraints and never infers unknown controls to
be adjustable.

## Timing facts

The tuner builds `PlannerTimingContext` from existing owners. It describes
supplied overrides, task/workflow parameter rules, candidate roles, epoch
ceilings, role workload sources, selected winner inheritance and its recovery
exceptions, partial-scope normalization, and validation/cooperative settings.
The source and inheritance helpers are shared with execution. Building context
does not select a winner, construct a speculative plan, or execute a plugin.

This is bounded timing information, not a proof that all model/plugin inputs
are feasible. Execution still validates the authored plan and applies the
existing precedence. An epoch ceiling is not a fixed epoch assignment, and
absence from `plan_overrides` is not proof of freedom after downstream rules.

## Evidence and limitations

Focused tests cover discovery refusal, explicit selection, lock immutability,
preflight-to-provider checking, role-source parity, and real tuner-to-bridge
transport with an offline provider recorder. Separate historical captures
compare final system/user bytes; they are not API calls or scientific runs.

The pending experiment-owned qualification must distinguish source preservation,
final prompt parity, archived-response replay, and fresh stochastic reruns.
Equal prompts cannot guarantee equal new LLM responses or GPU results. No
scientific score improvement is an acceptance condition for issue #372.
