# MLModelImplementor


## Structured evaluation prompt context

Model and custom-loss reasoning, code generation and repair receive the shared block. Evaluation preference does not change the declared training objective or grant measurement capability.

The run-scoped composition supplies this context through the shared append path.
Absence adds no bytes and never enters the new boundary under historical profiles.
The [evaluation contract](../../execute_tools/evaluation-contract.md#evaluation-prompt-rendering)
owns formatting, profile admission and runtime capability distinctions.

## Live output names

`ImplementorInput.validate_for_implementation()`, called first by `run()`,
checks `storage.local.run_name` when the local backend is selected and local
storage exists, before loss/model generation. Unsafe names raise `ValueError` through the shared filesystem-component rule;
valid names are preserved unchanged. Archived schemas remain readable.

> Reads a `ProposalOutput` and writes three files: a runnable PyTorch plugin (`{model_name}.py`), a description doc (`description.md`), and a test file (`test_{model_name}.py`). Two-call chain-of-thought (reasoning → code) wrapped in a 5-check validation pipeline plus a self-correction repair loop.

## Position in the pipeline

- **CLI entry**: **present** — `main()` reads a proposal record and accepts the minimal CLI field set. Richer task/model-I/O context is supplied by the typed workflow route; generated paths are caller/workspace-owned rather than a universal checkout destination.
- **Upstream**: `ml_model_proposal_agent` (provides `model_name`, `output_type`, `model_description`, `mathematical_definition`, `baseline_config`, `custom_loss_spec`, `inherited_components` via `ml_model_propose_to_ml_model_impl.py::local_full_spec` in `agent/schemas/protocols/`).
- **Downstream**: `ml_code_validator_agent` (consumes the three file paths + `model_description` + `mathematical_definition` for the eight-check validation pass via the `ml_model_impl_to_ml_model_valid` protocol).
- **Protocol (upstream)**: `ml_model_propose_to_ml_model_impl.py::local_full_spec` — maps `ProposalOutput.{candidate_id, model_name, output_type, model_description, mathematical_definition, baseline_config, custom_loss_spec, inherited_components}` into this node's `ImplementorInput`. The `reference_code` for any `inherited_components` (ancestor model source the implementor can read) is NOT loaded by the protocol — the workflow attaches it after the protocol returns (`workflows/model_exploration.py:2696`).

## Input

**Schema**: `ImplementorInput` in `agent/schemas/implementor.py`

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `model_name` | `str` | Yes | — | snake_case model type key. Used as the plugin filename and the `PLUGIN_MODEL_TYPE` constant. |
| `model_description` | `str` | Yes | — | Plain-English description of the architecture from the proposer. Injected into the reasoning prompt and written into the description.md file. |
| `mathematical_definition` | `str` | Yes | — | Precise layer-by-layer spec from the proposer. The LLM uses this to write `__init__` and `forward`. |
| `baseline_config` | `dict[str, Any]` | Yes | — | Safe starting configuration from the proposer. Used to derive sensible default values for the Pydantic config fields AND for the Phase B.2a baseline-schema-compatibility check (instantiate `PLUGIN_CONFIG_CLASS` with `baseline_config.model_config` to catch implementor-invented constraints). |
| `plugin_dir` | `str` | No | `{workspace}/generated/{run_name}/models` | Directory where the model plugin file is written. An explicit value is preserved; the reference workflow supplies a narrower per-attempt directory. |
| `test_dir` | `str` | No | `{workspace}/generated/{run_name}/tests` | Directory where the generated test file is written. An explicit value is preserved; the reference workflow supplies a narrower per-attempt directory. |
| `loss_dir` | `str` | No | `{workspace}/generated/{run_name}/losses` | Directory where a generated custom-loss plugin is written. An explicit value is preserved; the reference workflow supplies a narrower per-attempt directory. |
| `max_retries` | `int` | No | `2` | Maximum self-correction attempts after the initial code commit. On each retry the LLM receives the validation error and its previous code; its system prompt (`_build_repair_system_prompt`) carries the code call's full contract (see [Repair system prompt](#repair-system-prompt)). |
| `inherited_components` | `list[InheritedComponent]` | No | `[]` | The proposal's declared inherited components, mapped by the propose→impl protocol (#1540). Rendered next to `reference_code` in every model-generation call (see [Ancestor reference source](#ancestor-reference-source)). |
| `reference_code` | `dict[str, str]` | No | `{}` | Source code of referenced ancestor models, keyed by `model_type`. Supplied by the caller from `inherited_components` (see [Ancestor reference source](#ancestor-reference-source)). Rendered whole into the reasoning, code and every repair prompt so the implementor can carry over claimed components. |
| `expert_advice` | `str \| ExpertAdvice` | No | `""` | Structured guidance from upstream agents or orchestrators. Accepts a plain string or a structured `ExpertAdvice` object. |
| `human_advice` | `str \| None` | No | `None` | Optional human-provided guidance — **highest priority**, overrides `expert_advice` when present. Injected into the reasoning prompt as high-priority context. |
| `previous_validation_failure` | `str \| None` | No | `None` | Validator rejection feedback for this same proposal, rendered verbatim in the reasoning, code and every repair prompt (see [Validator rejection feedback](#validator-rejection-feedback)). The native workflow sets it from `workflows.proposal_failure_feedback.next_attempt_validation_feedback`: the latest rejection leads, followed (from the third attempt on) by an `Earlier implementation attempts for this proposal failed validation (oldest first):` block listing every earlier rejection (#1553; block owned by `agent.prompt_templates.attempt_history`, boundary `proposal.failure_attempt_history`). The candidate worker passes `None` (no implementation retry loop). |

### Workflow-populated fields

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `storage` | `StorageConfig` | No | `StorageConfig()` | Where this node reads its inputs and writes its own output record (e.g. `implementor_output_{run_name}.json`). The schema supplies a default factory; callers should provide an explicit workspace for real runs. Generated plugin/test paths are separate typed fields and are resolved from the caller-owned workspace when omitted. |
| `task_description` | `str` | No | `""` | Plain-English task description from `configs/task_config.yaml`, injected into the reasoning prompt's `{TASK_BACKGROUND}` block. |
| `forward_contract` | `ForwardContract` | No | `ForwardContract()` | The typed forward-pass contract from `configs/task_config.yaml`. Its `model_io` field carries the normalized Step-03 `ModelIOContract`, which since Step 04a is the authority for every contract-owned fact the implementor derives: the self-check probe, the generated plugin's contract comments, the generated test's class count, and the custom-loss probe pair. `None` = the legacy prose-only path, which reproduces the shipped behaviour exactly. |
| `hardware_context` | `HardwareContext \| None` | No | `None` | Live hardware manifest (Step 04a / OD-S4-1). Combined with `vram_budget_gb` through `HardwareContext.effective_cap_gb` to render the reasoning prompt's GPU-budget bullet. `None` (CPU-only host, test fixture, standalone invocation) renders a defined magnitude-free form — never a stale literal. |
| `vram_budget_gb` | `float \| None` | No | `None` | Active operator VRAM ceiling (GB) for this iteration, threaded from the workflow exactly as for the proposer. A budget above the physical 80% cap does not raise it. Finite and positive (`OperatorVramBudgetGb`, issue #1044); zero, negative and non-finite values are refused at launch. |

## Output

**Schema**: `ImplementorOutput` in `agent/schemas/implementor.py`

| Field | Type | Description |
|---|---|---|
| `model_type` | `str` | The `PLUGIN_MODEL_TYPE` key written into the plugin file. Same as the input `model_name`. |
| `model_file_path` | `str` | Absolute path to the written plugin file under the caller/workflow-selected generated model directory. |
| `description_file_path` | `str` | Absolute path to the written description file under the caller/workflow-selected generated model directory. Used by `result_interpretation_agent` when available. |
| `test_file_path` | `str` | Absolute path to the written test file under the caller/workflow-selected generated test directory. |
| `segmentation_applicability` | `Literal["temporal", "not_applicable"] \| None` | Echoed from `forward_contract.segmentation_applicability` on new-generation and registered-reuse outputs; copied by impl→valid for review disclosure. `None` is omitted from JSON, including the generated implementor record. Reuse does not introduce a new record write. |
| `model_io_contract` | `ModelIOContract \| None` | The normalized declaration this candidate was generated against, echoed from `forward_contract.model_io` (Step 04a). Mapped verbatim to `ValidatorInput` by the impl→valid protocol, so the validator probes against the declaration the implementor actually used rather than a second read of the task config. `None` on the legacy prose-only path. |
| `config_fields` | `dict[str, Any]` | Summary of the Pydantic config fields generated by the LLM. Keys are field names, values are their default values. Read by the downstream validator + the tuner. |
| `model_description` | `str` | Plain-English description of the architecture, passed through from `ImplementorInput`. Carried forward so the downstream validator can provide it to its LLM-review step. |
| `mathematical_definition` | `str` | Precise mathematical/architectural specification from the proposal, passed through from `ImplementorInput`. Used by the validator's LLM-review step to assess spec-vs-implementation alignment. |
| `baseline_config_adjustments` | `dict[str, ConfigAdjustment]` | Audit trail of field-level adjustments the implementor made to the proposer's `baseline_config["model_config"]` to satisfy its own Pydantic field constraints. Empty when the implementor accepted the proposer's values verbatim. |

## CLI usage

```bash
.venv/bin/python src/nodes/ml_model_implementor/ml_model_implementor.py \
    --workspace ./siderius_workspace \
    --run_name v1 \
    --provider gemini \
    --model_id gemini-3.1-pro-preview
```

The CLI reads `{workspace}/proposal_{run_name}.json` (the upstream proposal agent's output), builds a minimal `ImplementorInput` (no `reference_code`, no `expert_advice`, workspace-derived generated-code directories), runs the agent, and writes:
- `{workspace}/generated/{run_name}/models/{model_name}.py` (the plugin)
- `{workspace}/generated/{run_name}/models/{model_name}/description.md` (the description)
- `{workspace}/generated/{run_name}/tests/test_{model_name}.py` (the test)

**Limitations of standalone CLI use**:

- **No `reference_code`** — inherited-component carryover from past winning runs is skipped. The implementor reasons from `mathematical_definition` alone.
- **No `previous_validation_failure`** — if the downstream validator rejected a prior plugin, the CLI cannot replay that feedback.
- **No `expert_advice` / `human_advice`** — fresh attempt, no guidance carryover.

### CLI arguments

| Argument | Type | Default | Description |
|---|---|---|---|
| `--workspace` | `str` | `./siderius_workspace` | Root directory for reading the proposal and writing the output record. Richer workflow fields (task description, `ForwardContract.model_io`, and `implementor_blocks`) are not represented by this minimal CLI. |
| `--run_name` | `str` | `v1` | Filename suffix shared across the chain (proposal, implementor). |
| `--provider` | `str` (`gemini` \| `openai`) | `DEFAULT_LLM_PROVIDER` (`openai`) | LLM provider for both the reasoning and code calls. |
| `--model_id` | `str` | `None` | Specific model id. `None` selects the provider's default model (`default_model_for_provider`). |
| `--run_seed` | `int` in `[0, 2**53 - 1]` | none (generated) | Run seed for the model probes' `validation.probe` stream (issue #983). Omitted: a seed is generated through `core.seeding` and printed as `[seed] run_seed=N source=generated`. |

## Python API usage

```python
from nodes.ml_model_implementor.ml_model_implementor import MLModelImplementor
from agent.schemas.implementor import ImplementorInput
from agent.schemas.storage import StorageConfig, LocalStorageConfig

inp = ImplementorInput(
    model_name="attn_unet",
    model_description="UNet with multi-head self-attention in the bottleneck...",
    mathematical_definition="Encoder: Conv1d(1->32, k=7) -> MaxPool(2) -> ...",
    baseline_config={
        "model_config": {
            "segmentation_size": 16384,
            "batch_size": 4,
            "embed_dim": 32,
            "num_heads": 4,
        },
        # ... train_config, loss_config, sample_set_config, ...
    },
    # Optional inherited-component carryover:
    reference_code={"wavenet": "<source of wavenet.py>"},
    # Optional guidance + retry signal:
    expert_advice="prefer GroupNorm over BatchNorm",
    previous_validation_failure=None,  # set if the validator rejected a prior plugin
    # Storage for the output record:
    storage=StorageConfig(
        backend="local",
        local=LocalStorageConfig(workspace="./workspace", run_name="iter_001"),
    ),
)

agent = MLModelImplementor(provider="gemini", model_id="gemini-3.1-pro-preview")
output = agent.run(inp)  # -> ImplementorOutput
```

The constructor accepts `bridge_factory` (test injection — defaults to `LLMBridge`) and `max_retries` (defaults to `None`, infinite quota retry per project policy). Note `max_retries` on the constructor is the LLMBridge-level network retry; the **code self-correction repair count** is a separate field on `ImplementorInput` (`inp.max_retries`, default `2`).

**Probe seed (issue #983).** The constructor also takes
`probe_seed: SeedContext` — the run seed plus `(iteration, node_id or None,
attempt)`; the fixed workflow passes `node_id=None` and the 1-based
implementation number within the iteration, a candidate graph its node's
iteration and id (`phases.context_probe_seed`). The self-check refuses `None`. Model probes draw
from its `validation.probe` stream ([seeding](../../../docs/agent-reference/mechanisms/seeding.md#validation-probes)):
an in-process probe runs inside `seeded_scope`, a bounded probe child or
generated pytest receives it through `SIDERIUS_PROBE_SEED_CONTEXT`
(`core.probe_seeds.PROBE_SEED_ENV`); generated test bytes are unchanged. A
missing context raises `MissingRunSeed`. The standalone CLI is an entry
boundary: it binds `--run_seed` or generates a run seed (`core.seeding.resolve_run_seed`) and prints the `[seed]` line.

## Storage outputs

This node writes **four files** below the configured workspace by default:

- **Plugin file**: `{inp.plugin_dir}/{inp.model_name}.py` — runnable PyTorch plugin assembled from `PLUGIN_TEMPLATE` with LLM-generated sections substituted in. Defines `PLUGIN_MODEL_TYPE`, `PLUGIN_CONFIG_CLASS`, `PLUGIN_MODEL_CLASS`, `PLUGIN_OUTPUT_TYPE`. Default location: `{workspace}/generated/{run_name}/models/{model_name}.py`.
- **Description file**: `{inp.plugin_dir}/{inp.model_name}/description.md` — markdown description carried over from `model_description` + a code block with the `baseline_config`. Read by `result_interpretation_agent` to surface architecture knowledge in subsequent iterations.
- **Test file**: `{inp.test_dir}/test_{inp.model_name}.py` — pytest file rendered by `model_probe_test` for explicit contracts, or `task_model_validation` for task-owned fixtures. Tests observed output geometry, finite values, admissible dtype, backward propagation and config construction. `TEST_TEMPLATE` is retained only for absent-contract legacy callers.
- **Output record JSON** (in the workspace): `{storage.local.workspace}/implementor_output_{run_name}.json` — the validated `ImplementorOutput` (file paths + config_fields + adjustments + passthrough description/spec). Audit log only; the downstream node receives data through the protocol in memory.

Explicit generated-code directories remain supported for orchestrators. The reference workflow uses this to place every implementation retry in its own attempt directory, still below the run workspace.

## Key behavioral notes

- **Custom-loss parameters are generated defaults, not runtime overrides.**
  `CustomLossSpec.config_fields` describes fields and defaults to implement in
  `PLUGIN_LOSS_CONFIG_CLASS`. Native training instantiates that class with its
  defaults. `LossConfig` selects the custom plugin by `loss_name`; unknown keys
  in custom mode are rejected before execution rather than silently ignored.
  The existing builtin-only fields retain their established normalization and
  do not become plugin parameters. Changing plugin defaults requires a distinct
  implementation with the appropriate plugin identity; arbitrary per-attempt
  custom-loss parameter tuning is not supported.
- **Custom-loss target routing follows the task contract.** The template derives
  `PLUGIN_LOSS_TARGET_DTYPE` from the canonical supervision dtype through
  `agent.schemas.custom_loss_target`: int64 maps to `long`, float32 to `float`.
  Unsupported canonical representations are refused before paid generation.
  Generated JSON cannot override this metadata. Loss prompts use task prediction
  and supervision shapes, rather than imposing classifier-shaped tensors.
  Admission and numerical probing use the same validated target representation
  as native training. Contract-aware plugins with missing, malformed or
  contradictory metadata are refused on load/reuse; only genuinely uncontracted
  legacy plugins retain the missing-declaration integer default.
- **Custom-loss validation is task-compatible and data-free.** The implementor
  receives the same filtered inventory as the proposer/tuner. When a task's
  semantic target cannot be synthesized generically, the bound task may expose
  `custom_loss_validation_pair()` to return a tiny deterministic prediction /
  target pair. The framework validates tensor count, size, declared shape and
  dtype before paid loss reasoning/code and before generated-plugin import,
  then applies the existing finite,
  scalar, backward and finite-gradient checks. The provider never receives a
  dataset root or scope and is not a preprocessing hook. New generation runs a
  setup preflight after the compatible registry-reuse short circuit. A
  `CustomLossProbeSetupError` stops generation and the enclosing workflow;
  the single-iteration CLI writes its existing chain-halt marker. It is not
  generated-source repair feedback. Source/forward/gradient failures still use
  the existing repair budget.

  Preflight preserves the CPU PyTorch RNG and does not query or initialize CUDA.
  Each actual validation attempt still constructs its own pair, preserving the
  previous probe RNG sequence and repairs. Providers therefore receive one
  additional preflight invocation; they must remain deterministic and data-free.
  Arbitrary provider side effects and Python/NumPy random state are not rolled
  back. A provider that fails on a later invocation also raises the setup error
  without spending a source-repair call. The standalone
  `validate_custom_loss_plugin` API continues returning `str | None`;
  generation uses its typed-setup-error variant.

- **Two-call chain-of-thought.** Call 1 = `bridge.generate_text(IMPLEMENTOR_REASONING_PROMPT, ...)` — free-form reasoning about PyTorch modules, shape handling, config-field choices. Call 2 = `bridge.generate(IMPLEMENTOR_CODE_PROMPT, ...)` — commit to specific code sections as strict JSON. The LLM never writes raw plugin boilerplate — it writes only the marked sections (`init_body`, `forward_body`, `config_fields_code`, `helper_class_defs`, etc.) and `_assemble_plugin` substitutes them into `PLUGIN_TEMPLATE`.
- **5-check validation pipeline** runs after every commit/repair call (`_validate_code`):
  1. **Config field consistency** — every `config.<field>` referenced in `init_body` must have a corresponding `Field` declaration in `config_fields_code`.
  2. **Scalar-only config fields** — all config field values must be `int`, `float`, or `bool`. The hyperparameter tuner only searches scalar dimensions; strings/lists/dicts are rejected.
  3. **Syntax check** — `ast.parse(plugin_src)` on the fully-assembled plugin source.
  4. **Smoke test** — `_smoke_test_plugin` instantiates `PLUGIN_CONFIG_CLASS` from its own declarations, builds `PLUGIN_MODEL_CLASS(config)`, and runs a forward pass on a probe input, asserting the shape the plugin's declared contract requires. Since Step 04a both the probe and the expected shape come from `agent/skills/model_io_probe_skill.py`, derived from `forward_contract.model_io` — `[1, 64] → [1, 256, 64]` under the shipped TIDMAD declaration, `[1, 64] → [1, 16, 64]` under a task declaring 16 classes. With no contract the shipped geometry is reproduced exactly. When the baseline declared no `segmentation_size` the generated class declares it REQUIRED (see "Segmentation size is declared, never invented" below), so this check supplies the value `model_io_probe_skill.probe_config_kwargs(PLUGIN_CONFIG_CLASS)` returns — `PROBE_SYMBOLIC_EXTENT` (64), the same symbolic extent the probe input is realized at. A candidate that DID declare a size gets `{}` and is constructed with no arguments, exactly as before. That helper is the **one** owner of the rule; `ml_code_validator_agent`'s check 6 calls the same function on the same class, and neither node may keep a copy.
  5. **Baseline schema compatibility** (Phase B.2a) — instantiate `PLUGIN_CONFIG_CLASS` with the proposer's actual `baseline_config["model_config"]` (NOT defaults) to catch implementor-invented constraints (e.g. `multiple_of=2`) that reject the proposer's values. Adjustments the implementor itself made to `model_config` to fit its constraints are recorded in `ImplementorOutput.baseline_config_adjustments`. A rejection consisting of NOTHING but `segmentation_size` being missing is not reported: the baseline cannot satisfy a key it never stated, and the repair prompt forbids the LLM to touch that field, so reporting it would spend every repair attempt on an unsatisfiable instruction. Any other error — including a real violation arriving alongside it — is reported in full.
- **Self-correction repair loop.** On any validation failure, the implementor calls `bridge.generate(_build_repair_system_prompt(inp), ...)` with the previous code + the validation error message — up to `inp.max_retries` times (default 2). Total worst-case LLM calls per run: 1 reasoning + 1 commit + 2 repairs = 4.
- **Repair exhaustion keeps every attempt's error (#1538).** When validation still fails after `inp.max_retries` repairs, model generation and custom-loss generation both raise `ValueError` built by `_repair_exhausted_message`:

  ```
  Code generation failed after N attempts for '<model_name>': <final error>

  Earlier attempt errors (oldest first):
    Attempt 1: <error>
    Attempts 2, 3: <error shared by both attempts>

  The assembled plugin source:
  <source>
  ```

  (`Loss generation ... for '<loss_name>'` and `The assembled loss source:` for the loss flow.) The headline keeps the final error in its established position. The earlier-attempt block is rendered by `agent.prompt_templates.attempt_history` (prompt boundary `proposal.failure_attempt_history`): one line per distinct error string in first-occurrence order, an earlier error equal to the final one written as `same error as the final attempt`. It holds at most `max_retries` lines, each the exact error the corresponding repair prompt already carried; no character cap. With `max_retries=0` the message is byte-identical to the pre-#1538 text. The exception is `agent.prompt_templates.attempt_history.RepairExhaustedError`, a `ValueError` subclass, so every existing `ValueError` handler still catches it; its `str()` is exactly the text above, so the candidate worker's logged traceback and the native loop's console keep the full history and the source. The native loop's `previous_failures` entry is built from the exception's parts instead (#1554): `Node error: ValueError: <headline and earlier-attempt block>` plus only the source lines named by a SyntaxError location in the final error (`(<unknown>, line N)` or `(<file>.py, line N)`), through the `proposal.failure_cause` boundary (`workflows.proposal_failure_feedback.repair_exhausted_entry`). The full source never reaches the proposer.
- **Common-mistake patching** (`_patch_common_mistakes`). Before validation, known LLM quirks get rewritten in-place: `self.embedding(input)` → `self.embedding(x)` (Python keyword collision), trailing `$` artefacts stripped, etc. This avoids burning a repair slot on cosmetic LLM errors.
- **Plugin contract enforced by `PLUGIN_TEMPLATE`.** Every generated plugin defines exactly four module-level attributes — `PLUGIN_MODEL_TYPE`, `PLUGIN_CONFIG_CLASS`, `PLUGIN_MODEL_CLASS`, `PLUGIN_OUTPUT_TYPE` — in that order. The plugin loader (`core/plugin_loader.py`) refuses to register a plugin missing any of these. The LLM never writes the contract; only the section bodies.
- **Forward-pass shape contract follows the declared `output_type`** (V21 PR A). Input and output rank/dimensions come from the declared `ModelIOContract`; the output form depends on the contract the proposal committed to:

  | `ImplementorInput.output_type` | emitted `PLUGIN_OUTPUT_TYPE` | forward output |
  |---|---|---|
  | `classifier` (default) | `"classifier"` | Contract-derived float logits; class cardinality and axes come from the task's declared `ModelIOContract` |
  | `regressor` | `"regressor"` | Contract-derived float prediction; axes and dimensions come from the task's declared `ModelIOContract` |

  The DECLARATION selects the form; the task's `ModelIOContract` supplies the facts inside it. A `classifier` declaration under a task that declares no class alphabet fails closed rather than guessing a cardinality.

  Derived once by `_render_output_contract` and used in three places, which must stay in step: the emitted `PLUGIN_OUTPUT_TYPE` constant and forward-contract comment, the generated `test_forward_shape` (which reads `PLUGIN_OUTPUT_TYPE` and uses `model_output_geometry` for explicit contracts), and `_smoke_test_plugin`. An architecture that fails the shape its own declaration requires fails the smoke test and triggers a repair. The default is a legacy read; a production proposal always sets `output_type` explicitly.
- **Template input validation** (#1361). Before bridge calls or filesystem effects,
  `ImplementorInput.validate_for_implementation` resolves the shared typed
  `agent.schemas.implementation_template_config` projection. `_assemble_plugin`
  consumes that projection, and `_declared_segmentation_size` delegates to it.
  Model-section key presence wins over the legacy training segmentation alias
  or training batch, including model segmentation null suppressing the alias.
  Segmentation is strict positive int or absent/null; batch is a positive int
  with numeric string/integral-float coercion and boolean/null refusal, default
  1 when omitted. No template batch upper cap is invented. Proposal structural
  repair uses the same owner. Baseline serialization is unchanged. Registered
  reuse skips generated batch/legacy alias checks and keeps registered-schema
  ownership; existing model segmentation validation remains global.

- **Segmentation size is declared, never invented** (C12-P / F-12e-G1). `_assemble_plugin` does not *consume* a `segmentation_size` — it *writes a declaration* into the generated class. It therefore emits one of exactly two lines:

  | baseline `model_config` / `train_config` | emitted into `PLUGIN_TEMPLATE` |
  |---|---|
  | declares `segmentation_size: N` | `segmentation_size: int = Field(default=N, ge=1)` |
  | declares none | `segmentation_size: int = Field(ge=1)` — **required, no default** |

  Before this the framework filled an absent key with `40000`. That literal became the generated class's own default, was registered, and came back through `get_config_class` → `estimator.resolve_model_field` → the tuner's `_resolve_declared_segmentation_size` as if the task had declared it — so that helper could never return `None` for a plugin, and the task's named refusal in `execute_tools/tidmad_data_path.py` was unreachable from outside. It also mis-priced VRAM by 278× for a Pets-scale (144) candidate, rejecting a feasible architecture and burning a tuner attempt.

  The field always EXISTS on the generated class (`train_engine_sandbox.py` and `inference_single.py` read it as an attribute) and `_TEMPLATE_CONFIG_FIELDS` still forbids the LLM to declare it. **Behaviour change**: a run whose proposal *and* plan both omit the key now reaches a named task refusal instead of silently training and pricing at 40000. Built-in models declare the field in their own config classes and are unaffected. Contract-aware generated tests construct through `probe_config_kwargs`, respecting fixed temporal extents; only the absent-contract legacy template retains its literal construction. The implementor prompt's `train_config` context line is likewise rendered only when a value was declared, so a foreign composed run never sees a TIDMAD-scale number it did not state.
- **`reference_code` carries ancestor source verbatim.** When `inherited_components` claims a primitive from a prior model (e.g. "spectral_conv from gated_fno"), the native workflow loads the source of `gated_fno.py` into `reference_code["gated_fno"]`; the implementor renders it into every model-generation call (see [Ancestor reference source](#ancestor-reference-source)). The downstream validator's inheritance check verifies the claimed primitive's regex actually matches the new plugin's source.

## Ancestor reference source

Owner: `src/nodes/ml_model_implementor/reference_code.py`. Issue #1530.

- **Who supplies it.** The implementor never loads source. Callers fill `ImplementorInput.reference_code` before `run()`: the native exploration loop (`workflows/model_exploration.py`) calls `nodes.proposal_helpers.load_model_source` for each distinct, nonempty `source_id` of an `inherited_components` entry with `source_type == "experiment"` and passes the sources it finds through `workflows.candidate_requests.enrich_implementation_request`. The candidate worker currently passes `{}` (tracked by #1243); the standalone CLI passes none. `load_model_source(model_type, baseline_isolation=...)` withholds every bundled built-in's source under baseline isolation (#1541), so an isolated run's ancestor claim on a baseline gets no reference code (the inherited-components line then says the ancestor source is not available).
- **Where it is rendered.** `reference_code_section(reference_code, stage)` is the single renderer. `_build_reasoning_prompt` (stage `"reasoning"`, between human guidance and the previous-validation-failure block), `_build_code_prompt` (stage `"code"`, after the implement advice) and `_build_repair_prompt` (stage `"repair"`, after the baseline `model_config`, on every repair attempt) embed its output unchanged. The loss flow has no reference input.
- **Content.** One `## Reference Code (from ancestor models)` section: usage rules (carry over the computation of the parts the description keeps and change only what the proposal changes, otherwise use it for architectural ideas; helper classes and functions defined in a reference are not importable and the template has no slot for class definitions, so their logic is inlined in `init_body` / `forward_body` with `nn.ModuleList`, `nn.Sequential` and the allowed primitives, never defined or referenced by name; `self.config` access is forbidden), then each source whole in a fenced block under `### <model_type> (ancestor source)`. The native text is identical for all three stages.
- **Order.** Entries render in sorted `model_type` order regardless of the mapping's insertion order, and the native loop also iterates its ancestor ids sorted. Before #1530 the loop iterated a `set`, whose order varies with `PYTHONHASHSEED` across processes, so prompts with two or more ancestors were order-dependent.
- **Inherited components (#1540).** `ImplementorInput.inherited_components` carries the proposal's `inherited_components`, mapped field-to-field by `ml_model_propose_to_ml_model_impl.local_full_spec` (so every caller of the protocol, native loop, candidate worker and toolkit, supplies it). `inherited_components_section(components, supplied_sources, stage)` in the same owner module renders `## Inherited Components (declared by the proposal)`: one line per component in proposal order with its source kind and id, the run when given, for experiment sources whether the ancestor source is below or not available, and the contribution evidence. It sits immediately before the ancestor-source section in the reasoning, code and every repair prompt. The validator's regex patterns are deliberately not rendered (showing the verifier's pattern invites code that matches the pattern instead of carrying the component). Rendered through the boundary `implementor.inherited_components(components, supplied_sources, stage)`, entered only when the list is nonempty; an empty list adds no bytes.
- **Size.** Each call carries the section exactly once; it is not repeated per error-history entry, so a code or repair prompt grows by the same bytes the reasoning prompt carries. Sources are never truncated or summarised: a partial source reproduces the failure the section prevents (a kept helper missing from the code call, then `NameError`). No character cap is applied; the provider's own context limit remains the only bound, as for the reasoning call.
- **Absence.** An empty mapping renders no bytes in any prompt and never enters the prompt boundary, so prompts for proposals without ancestors are byte-identical to the pre-#1530 renderers (pinned by the `pb5_no_reference_*` goldens).
- **Prompt boundary.** `render_reference_code_section(reference_code, stage)` is the published `implementor.reference_code` boundary. A bound prompt profile that does not declare it raises `PromptProfileIntegrityError` (run-fatal, #1542) only when an ancestor source is present; an experiment-owned profile reproduces an older rendering by returning per-stage text (for example the pre-#1530 reasoning-only block, and `""` for `"code"` and `"repair"`).

## Validator rejection feedback

Owner: `src/nodes/ml_model_implementor/validator_feedback.py`. Issue #1572.

- **Input.** `ImplementorInput.previous_validation_failure`: the latest validator rejection of an earlier implementation of the same proposal, followed (since #1553) by every earlier rejection. Set by the native workflow; `None` on the first attempt and in the candidate worker.
- **Where it is rendered.** `validator_feedback_section(feedback, stage)` is the single renderer for all three calls, which are separate, stateless requests:
  - `"reasoning"` (`_build_reasoning_prompt`, between the ancestor section and the probe contract): the established `## ⚠ Previous Implementation Failed Validation — Fix This` block, rendered natively and not through a prompt boundary. Its bytes are unchanged since before #1572, so historical profiles need no new declaration for it.
  - `"code"` (`_build_code_prompt`, after the implement advice and before the ancestor section) and `"repair"` (`_build_repair_prompt`, after the baseline `model_config` and before the ancestor section, on every repair attempt): `## ⚠ Previous Implementation Failed Validation — Do Not Reproduce`, a one-line instruction, then the feedback verbatim. Rendered through the published boundary `implementor.validator_feedback(feedback, stage)`; the native text is identical for both stages.
- **Size.** Each call carries the feedback exactly once; it is not repeated per repair error-history entry. Its length is bounded by its producer (`workflows.proposal_failure_feedback`: one line per distinct rejection, at most `max_impl_attempts - 1` rejections).
- **Absence.** `None` or `""` renders no bytes in any prompt and never enters the boundary (pinned by the `pb5_no_rejection_*` goldens).
- **Prompt boundary.** A bound profile that does not declare `implementor.validator_feedback` raises `PromptProfileIntegrityError` (run-fatal, #1542) when a code or repair prompt is built for an implementation attempt after a rejection. An experiment-owned profile restores the pre-#1572 prompts by returning `""` (proven against the 5ccb436f8 goldens by `TestPB5NoReferencePrompts` and `TestPB5PreFix1530ProfilePin`).

## Repair system prompt

Owner of the constraint text: `IMPLEMENTOR_CODE_CONTRACT` / `IMPLEMENTOR_LOSS_CODE_CONTRACT` in `ml_model_implementor.py`; owner of the repair instructions and boundary: `src/nodes/ml_model_implementor/repair_prompt.py`. Issue #1574.

- **Why.** Every repair is a separate, stateless request. Before #1574 its system prompt was a short constant (`IMPLEMENTOR_REPAIR_PROMPT` / `IMPLEMENTOR_LOSS_REPAIR_PROMPT`, now removed) saying the hard constraints "from the previous prompt still apply"; the repair request never received that prompt.
- **One contract text.** `IMPLEMENTOR_CODE_PROMPT = _IMPLEMENTOR_CODE_INTRO + IMPLEMENTOR_CODE_CONTRACT` and `IMPLEMENTOR_LOSS_CODE_PROMPT = _IMPLEMENTOR_LOSS_CODE_INTRO + IMPLEMENTOR_LOSS_CODE_CONTRACT` (both byte-identical to their pre-#1574 values). The contract is the output JSON fields plus every hard constraint (forward signature, output shape, import allow-list, helper-class ban, scalar config fields, Pydantic v2 kwargs, divisibility rules; for losses the scalar-return, gradient and no-`detach` rules).
- **Model.** `_code_contract(inp)` substitutes `{OUTPUT_SHAPE}` and appends `render_native_training_appendix()`. The code call's system prompt is `_IMPLEMENTOR_CODE_INTRO + _code_contract(inp)` (unchanged bytes); every repair call's is `render_repair_system_prompt("model", _code_contract(inp))`: repair instructions followed by the same contract. The native-training appendix is included because it states the execution facts that govern the code sections a repair rewrites, exactly as for the first commit; the appendix owner renders it, nothing is copied.
- **Loss.** `_build_loss_repair_system_prompt()` = `render_repair_system_prompt("loss", IMPLEMENTOR_LOSS_CODE_CONTRACT)`. The loss code call has no native-training appendix, so its repair has none.
- **Prompt boundary.** `render_repair_system_prompt(kind, code_contract)` is the published `implementor.repair_system` boundary, entered on every repair call (built per repair, never when no repair runs). A bound profile that does not declare it raises when a repair is requested. An experiment-owned profile restores the pre-#1574 system prompts by returning the historical constant for each `kind` (proven by `TestPB5RepairPrompts.test_profile_restores_pre_1574_repair_system_prompts` against the `pb5_pre1574_*` goldens).

## Dependencies

- **LLM**: 2–4 call sites per run, all via `LLMBridge`:
  - **Reasoning** — exactly one `bridge.generate_text(IMPLEMENTOR_REASONING_PROMPT, ...)` call per run.
  - **Code commit** — one `bridge.generate(_build_code_system_prompt(inp), ...)` call (strict JSON; `IMPLEMENTOR_CODE_PROMPT` with `{OUTPUT_SHAPE}` substituted, plus the native-training appendix).
  - **Repair** — up to `inp.max_retries` (default 2) `bridge.generate(_build_repair_system_prompt(inp), ...)` calls when validation fails (loss: `_build_loss_repair_system_prompt()`).
  - The three call kinds are independent, stateless requests: each receives only its own prompt. Inputs a later call needs (the ancestor reference section, probe contract, implement advice, execution constraints) are rendered into that call's prompt, not inherited from the reasoning text.
- **GPU**: not required. The `_smoke_test_plugin` forward pass runs on CPU with a tiny probe input; no GPU needed even when the eventual training will use one. `hardware_context` is read only to render the prompt's capacity bullet, never to select a device.
- **External services**: none. Depends on the upstream proposal file (in CLI mode) or upstream protocol (in workflow mode). No network calls outside `LLMBridge`. Filesystem dependencies: writes plugin + description + test under `agent_generated/`, writes the output record JSON under the workspace; reads the upstream proposal JSON when running standalone.


### Candidate probe geometry

An optional task-owned input provider supplies semantically valid synthetic
inputs to the implementor, generated tests and validator. See the
[task-owned probe contract](../../agent/skills/task_model_probe.md) for declaration,
identity transport and setup-error handling. Without that capability, existing
random-input recipes remain unchanged.

The shared `model_io_probe_skill` owns probe geometry. Temporal
candidates are checked at their validated `segmentation_size`; required lengths
use the fixed input contract when one exists. A fixed contract/config conflict
is reported explicitly before the model forward pass. The synthetic length 64
is only a fallback when no length is declared, never a requirement that every
model support length 64. Config, input and expected output use the same extent.
Non-temporal contracts retain their own geometry. The check does not change
training configuration or certify model quality.

## Native training lifecycle boundary

See [checkpoint selection](../../../docs/reference/checkpoint-selection.md) for
`train_config.checkpoint_selection`, the unchanged default, fixed-validation
requirements and exported-epoch receipts. Proposal, implementation and review
prompts share the native training capability disclosure. It distinguishes
uninitialized target transforms and unsupported lifecycle requests from
executed interventions; trainability and specification alignment remain separate.

The optional [scoped target standardization](../../../docs/reference/target-standardization.md)
policy fits training-only statistics, exports original-unit predictions and
persists a reconstruction-bound transform. It defaults to `none`.


## Explicit rendering profiles

The reasoning and code system messages obtain the native-training appendix through `native_training.appendix`. The reasoning, code and repair user messages obtain the ancestor section through `implementor.reference_code` only when a source is supplied (see [Ancestor reference source](#ancestor-reference-source)). A repair-exhaustion message obtains its earlier-attempt block through `proposal.failure_attempt_history` only when at least one repair ran. The code and repair user messages obtain the validator-rejection section through `implementor.validator_feedback` only when `previous_validation_failure` is set; the reasoning block is rendered natively. Every repair system message is rendered through `implementor.repair_system` (see [Repair system prompt](#repair-system-prompt)). An explicit run-scoped rendering profile may replace any of these; native behavior is unchanged when none is bound. Proposal inputs, code generation, response validation and implementation checks retain their existing owners.

Composition declares the optional `prompt_renderer` and pins its identity.
See the [task-composition contract](../../../docs/reference/task-composition.md#explicit-prompt-rendering-providers)
for installation, binding, failure behavior and new-workspace requirements.


## Shared execution-constraint context

The input's optional `constraint_context` is a typed, read-only projection of
existing run authorities. It is appended to semantic LLM calls and their
correction/repair requests; deterministic enforcement remains unchanged.
Absent context is disclosed as incomplete, never unrestricted. The workflow
passes one snapshot through public protocols; explicit historical transport
disabling does not weaken enforcement or synthesize replacement context.
See the [disclosure contract](../../../docs/agent-reference/mechanisms/constraint-disclosure.md)
for call coverage, planner/reflector timing snapshots, resume identity and
experiment-owned historical rendering requirements.

## Incoming generated-model configuration

`MLModelImplementor.run` first calls `ImplementorInput.validate_for_implementation`
to validate the execution-bound baseline using
`agent/schemas/generated_model_config.py` before model or custom-loss API calls.
Novel architecture defaults must be scalar `int`, `float` or `bool` values;
incompatible values are refused with their `baseline_config.model_config` field
paths. The framework does not rewrite scientific structure into another model.
Routing identifiers and template-owned fields keep their existing contracts;
train/loss configuration is outside this check. Schema deserialization and protocol
transport remain available for archived records and offline prompt reconstruction;
these operations do not establish execution eligibility.

A populated nested `model_config.model_name` selects reuse and preserves the
registered model's structured configuration. Existing registry checks still own
availability. Merely naming a registered `model_type` does not select reuse.
The code self-check and downstream validator share the scalar-default predicate,
so correcting a proposal cannot introduce a competing type rule downstream.


## Generated artifact names

Live eligibility also checks the model name, selected custom-loss name and
consumed registered reuse names before any loss or model generation call.
`core/generated_artifact_name.py` owns the component rule: reject empty names,
`.` / `..`, either path separator, colons and Unicode control characters.
Valid names are returned unchanged, including capitalization, hyphens, periods
and Unicode. Unused legacy fields do not acquire new restrictions.

Direct generation, probe, staging and promotion boundaries independently enforce
this rule before name-derived effects. Probe helpers retain their error-string
channel; live eligibility raises `ValueError`. Archival schema decoding remains
permissive. Component validation does not promise universal OS filename
portability, safe generated Python syntax or confinement against existing symlinks.

Independent output symbols are bound from actual outputs, never forced to the synthetic input extent. Shared symbols and fixed dimensions remain mandatory. See [probe ownership](../../agent/skills/model_io_probe_skill.md) for validation and synthetic-target refusal semantics.

### Native output record encoding

The native output writer delegates to `core.record_encoding` for versioned
strict JSON, preserving typed non-finite floats. Load with the output schema's
`model_validate_json`; legacy unversioned records remain supported. The
[core contract](../../core/core-contract.md#versioned-non-finite-record-json-issue-1111)
owns metadata, legacy projection and digest impact. Legacy records may contain null where a float was non-finite. New native output
and `LocalRecorder` writes preserve that float through the versioned encoding.
