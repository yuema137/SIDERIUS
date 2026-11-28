# MLModelProposalAgent


## Structured evaluation prompt context

Legacy and pipeline messages, including corrections/retries, receive the shared user-message block. Comparison and causal metric context refer to that block; prediction direction/refutation rules still apply to their named metric.

The run-scoped composition supplies this context through the shared append path.
Absence adds no bytes and never enters the new boundary under historical profiles.
The [evaluation contract](../../execute_tools/evaluation-contract.md#evaluation-prompt-rendering)
owns formatting, profile admission and runtime capability distinctions.

## Live output names

`run()` checks `storage.local.run_name` before proposal work when the local
backend is selected and `storage.local` exists. Unsafe names raise `ValueError` through the shared filesystem-component rule;
valid names are preserved unchanged. Archived schemas remain readable.

> Reads the structured interpretation from `result_interpretation_agent` and proposes a new neural architecture that addresses the identified bottlenecks. Supports two modes: a 2-call legacy chain-of-thought (reasoning → commit) and a 3-stage configurable pipeline (comparison → causal reasoning → proposing) for production runs.

## Position in the pipeline

- **CLI entry**: **present** — `main()` reads an interpretation record and builds a minimal legacy-mode `ProposalInput`. Its advisory estimates and prompt constraints do not create deterministic hardware locks; richer pipeline context is supplied by the workflow route.
- **Upstream**: `result_interpretation_agent` supplies `interpretation_evidence`. Workflow-owned edges may additionally attach `literature_review_evidence` and `data_analysis_evidence` as separate typed fields, so external claims never become indistinguishable from observations measured on the run's data.
- **Downstream**: two downstream consumers via separate protocols:
  - `ml_model_implementor` — consumes `model_name`, `output_type`, `model_description`, `mathematical_definition`, `baseline_config`, `custom_loss_spec` via `ml_model_propose_to_ml_model_impl.py::local_full_spec` (`agent/schemas/protocols/`).
  - `ml_hyperparameter_tune_agent` — consumes `expert_advice` and `baseline_config` via the fan-in `ml_model_valid_to_ml_model_tune.py::local_validated_model`, which takes this node's `ProposalOutput` beside the validator's `ValidatorOutput`; there is no separate proposal→tuner protocol module.
- **Protocols (upstream)**: `local_full_context` builds the base input from Interpretation and chain state; `ml_literature_review_to_ml_model_propose.local_typed_evidence` and `data_analysis_to_ml_model_propose.local_typed_evidence` attach bounded evidence independently.

## Data Analysis literal measurement presentation

`data_analysis_to_ml_model_propose.local_typed_evidence` projects cited
`QuantitativeResult` instances from validated `DataAnalysisReport` into
`ProposalInput.data_analysis_evidence`. It preserves raw values. Both legacy
reasoning and the live pipeline call the single
`agent.prompt_templates.proposal.render_data_analysis_evidence` owner.
Literal string values use the existing `_single_line_label` presentation rule:
any Python `splitlines()` separator or a leading double quote selects reversible
ASCII JSON string encoding within the existing `Measurement` line. This covers
CRLF, CR, LF, VT, FF, FS, GS, RS, NEL, LS and PS, including embedded backtick/tilde
fence text; no content is dropped. Ordinary single-line strings and non-string
numeric/boolean/null formatting retain their prior bytes. Summaries, findings,
modeling relevance and descriptions remain narrative prose. This is line-boundary
containment, not an inline-Markdown filter or general prompt-injection guarantee.

Stored reports, typed protocol semantics and scientific scoring are unchanged.
Affected multiline/leading-quote string prompts intentionally change; rendering
assembly identity tracks the source change even for unchanged numeric prompts.
Historical prompt reproduction requires the original pinned source/profile or
separately qualified external profile, without rewriting archives or adding a
framework paper exception. Regression ownership:
`tests/unit/agent/protocols/test_analysis_measurement_rendering.py` exercises
validated report/protocol projection, raw-value preservation, numeric byte pins,
legacy delivery and the live pipeline’s final proposing-stage bridge prompt.

## Input

### Stage model routing

The public node module exports immutable `ProposerRoute`, `ProposerRouting`
and the pure `resolve_proposer_routing(legacy, stage_options)` resolver. A route
contains provider, model_id, reasoning_effort, max_output_tokens, max_retries
and an optional `transport` carrier (`PydanticTransportConfig`, excluded from
serialization when unset; workflow `openai_background` projects it per stage
and stages never inherit another stage's carrier). The agent's read-only `routing` property exposes the resolved
settings without inspecting private modules. This describes configured
settings; provider-level model defaults still belong to LLMBridge.

The constructor accepts flat `{stage}_{field}` keyword overrides for
`comparison`, `reasoning`, and `proposing`, including
`reasoning_reasoning_effort`. Missing keys inherit the legacy constructor
settings; explicitly supplied `None` or `0` is preserved. The options are
validated by `nodes.proposer_routing.ProposerStageOptions` (extra keys
forbidden): any other keyword name raises `UnknownProposerStageOption`, a
`TypeError` naming the unknown keys and listing the accepted ones, before any
bridge is constructed (#1536). An invalid value still raises `ValidationError`.
WorkflowLLMConfig
transports the complete nested configuration into these overrides. Different
stages may use different reasoning efforts, output limits and provider retry
limits.

Comparison calls and vocabulary repairs use comparison routing. Causal reasoning,
boldness repairs and causal corrections use reasoning routing. Final proposal
calls and structural retries use proposing routing. Custom reasoning stages use
reasoning routing. Legacy two-call mode uses reasoning routing for both calls.
Prompt rendering, structural retry policy and response validation are unchanged.

`self.bridge` remains the eager reasoning bridge. Other routes are constructed
lazily when used and reused when all five route fields match. Disabled stages
do not initialize additional clients. `set_run_context` binds existing bridges
and retains the same context for later bridges; the workflow calls this agent
method even though the agent also exposes `bridge`; calling
`bridge.set_run_context` directly binds only the reasoning bridge, so calls on
separately routed stages write no usage rows. Context failures propagate
before a newly created bridge enters the cache.

Historical reproduction is configured by the experiment consumer: explicitly
select the former actual reasoning route in all three stage entries. Infra does
not silently restore the previous ignored-configuration behavior.

**Schema**: `ProposalInput` in `agent/schemas/proposal.py`

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `interpretation_evidence` | `ProposerInterpretationEvidence` | Yes | — | **The node's ONE interpretation contract** (Step 10 / P3). A typed CONSUMER VIEW of the upstream interpretation — 30 declared fields, the measured union of what this node actually reads: `key_findings`, `bottlenecks`, `take_home_message`, `model_types`, `model_descriptions`, per-model best/valid/worst scores, score tables, params, training segments, the prediction track record, vocabulary health, the deterministic HealthGate evidence, and `metric_identity` (the run's metric id + direction). Built by the ONE projection authority `build_proposer_evidence(mapping)` (`agent/schemas/proposer_evidence.py`) at BOTH entrypoints — the protocol `local_full_context` from `InterpretationOutput.model_dump()`, and the standalone CLI from the persisted `interpretation_{run_name}.json`, which is the same shape. Absent keys take documented per-field absence semantics (a legacy artifact still renders); a present-but-malformed value fails closed at the boundary; a malformed `metric_identity` becomes `None`, a NAMED absence, never a guessed direction. It REPLACED `interpretation: dict[str, Any]`, the raw upstream dump that two independent readers mined with `.get()` — see Key behavioral notes. |
| `literature_review_evidence` | `ProposerLiteratureReviewEvidence \| ProposerLiteratureReviewEvidenceCollection \| None` | No | `None` | Bounded cited external claims with contributor calibration and source references. A named collection preserves each review separately and in caller order; the singular wire shape stays unchanged. Rendered separately from observations. |
| `data_analysis_evidence` | `ProposerDataAnalysisEvidence \| None` | No | `None` | Bounded report findings, quantitative measurements, coverage and limitations projected from certified Data Analysis results. |
| `existing_model_types` | `list[str]` | No | `[]` | Model type keys already registered in `MODEL_REGISTRY`. The proposer MUST NOT reuse any of these names; the run aborts if the LLM proposes a duplicate. |
| `constraints` | `list[str]` | No | `[]` | Advisory guidance for proposal synthesis (e.g. `"VRAM < 10 GB"`, `"params < 50M"`, `"no external dependencies"`); deterministic runtime policy remains the authority for admission and enforcement. |
| `enable_structured_health_feedback` | `bool` | No | `False` | V19 PR 3 prompt flag. **OFF (default): the reasoning prompt is byte-identical to pre-PR3** (golden-parity tested) even when the interpretation dump carries the structured fields. ON: one `[HEALTHGATE EVIDENCE]` block renders (see Key behavioral notes). Informational only — never routes or rejects proposals. Threaded by `local_full_context`; part of the run-invariants lock. |
| `baseline_isolation` | `bool` | No | `False` | **arXiv U3 (#260, ruling R6)** — the WITHOUT arm's explicit isolation flag, set by the workflow. When `True`, the prompt surface names no bundled baseline: `render_available_models` uses the isolated fallback/header (no built-in branch offered) and `load_stage_prompt` substitutes neutral example literals (`exemplar` / `1.23`) for the shipped `wavenet` / `5.57` tokens in `comparison_stage.md` / `causal_reasoning_stage.md`. The comparison stage's candidate source block withholds every bundled built-in's source (`enrich_candidates_with_source(..., baseline_isolation=True)`, #1541). **Every non-isolated render is byte-identical to pre-U3** — pinned against the base template sha256. The workflow additionally REFUSES a proposal naming a bundled built-in, as its model, its reuse target or an `experiment` ancestor in `inherited_components` (#1614; namespaced `external_agent`/`human` ids never name a model type) (`BaselineIsolationViolation`, fed back as `previous_failures`) before the implementor. |
| `reasoning_pipeline` | `ReasoningPipelineConfig` | No | `ReasoningPipelineConfig()` | Configurable reasoning pipeline (comparison → reasoning → proposing). When any stage is enabled, pipeline mode runs; otherwise legacy mode runs. Set at the workflow level. |
| `expert_context` | `list[ExpertContextItem]` | No | `[]` | Polymorphic upstream context — human advice, agent findings, etc. Each item carries a `source`, `kind`, `content`, and `source_ref` for attribution. The channel external agents (literature review, future physics) populate. |
| `agent_cards` | `list[AgentCard]` | No | `[]` | Self-descriptions of all external agents contributing context this round. Rendered as a "Contributors" section above the Expert Context block. Carries `trust_level` (`hard_limit` / `strong_prior` / `soft_prior`) for synthesis-rule routing. |
| `mindset` | `str \| None` | No | `None` | Mindset block injected at `{# EXPLORATION_MODE_BLOCK #}` in the causal-reasoning stage prompt. Overrides the default `_explore.md` / `_exploit.md` fallback. |
| `vocab_seed` | `list[VocabEntry]` | No | `[]` | The runtime vocabulary available to the reasoning pipeline (canonical seed + promoted candidates + active candidates). Populated by the upstream interpretation node via the protocol. |
| `is_trial` | `bool` | No | `hyperparam_tuning.DEFAULT_IS_TRIAL` (`True`) | Whether the run uses trial (sparse) sampling; this selects inputs to the static `estimate_proposal_time` advisory. |
| `trial_strategy` | `Literal["snapshot", "anchors", "target"]` | No | `"snapshot"` | Sampling strategy for the training scope: `snapshot` (all 20 files), `anchors` (files 0/10/19), `target` (caller-specified files). Mirrors `HyperparamTuningInput.trial_strategy`. |
| `trial_portion` | `float` | No | `0.1` | Fraction of segments per file for the training scope. Mirrors `HyperparamTuningInput.trial_portion`. |
| `target_files` | `list[int]` | No | `[]` | File indices to sample from. Required when `trial_strategy="target"`. |
| `train_portion` | `float` | No | `0.1` | Per-epoch fraction supplied to the static proposal-time estimate; it does not trigger data sampling in the proposer. |
| `trial_time_budget_minutes` | `float \| None` | No | `None` | Configured Trial minutes, delivered independently in every proposer request and used by the static advisory when `is_trial=True`. `None` renders as not configured in this input; the advisory never rejects or revises a proposal. |
| `formal_time_budget_minutes` | `float \| None` | No | `None` | Configured Formal minutes, delivered independently in every proposer request and used by the static advisory when `is_trial=False`. `None` renders as not configured in this input; the advisory never rejects or revises a proposal. |
| `vram_budget_gb` | `float \| None` | No | `None` | Active operator-defined VRAM ceiling (GB) for the upcoming tuning iteration. Workflow picks trial vs formal budget based on `is_trial`. Finite and positive (`OperatorVramBudgetGb`, issue #1044); zero, negative and non-finite values are refused at launch. |
| `data_dir` | `str \| None` | No | `None` | Caller-selected physical data root forwarded to the workflow/runtime when supplied. The proposer preflight is a static estimate: it performs no HDF5/data access and does not switch to a synthetic fallback when this value is absent. |
| `debug_dump_proposing_prompt_path` | `str \| None` | No | `None` | Debug instrumentation: when set, pipeline mode writes the rendered proposing-stage system prompt to this path before calling the LLM. Useful for offline prompt audits (Checkpoint P). |
| `human_advice` | `str \| ExpertAdvice \| None` | No | `None` | **DEPRECATED** — use `expert_context` instead. Legacy human-provided guidance. When present, the upstream `local_full_context` protocol wraps it into an `ExpertContextItem` with `source="human"`. |

### Workflow-populated fields

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `storage` | `StorageConfig` | Yes | — | Where the node reads its inputs and writes `proposal_{run_name}.json`. In standalone CLI use, constructed by `main()` from `--workspace` + `--run_name`; in workflow use, populated by `workflows/model_exploration.py`. |
| `hardware_context` | `HardwareContext \| None` | No | `None` | Live hardware manifest from `core.hardware_context.get_or_create()`. Populated by the workflow on GPU-enabled hosts; `None` for CPU-only / test stubs and uses deterministic priors in the static proposal-time estimate. |
| `task_description` | `str` | No | `""` | Plain-English task description, authored in `configs/task_config.yaml`. Populated by the workflow via `get_task_description(load_task_config())` and by the standalone CLI in `main()`. Rendered into the `{TASK_BACKGROUND}` block of the legacy reasoning prompt AND — since PR 01b — into the `{task_background_block}` placeholder of all three pipeline stage system prompts. The `""` default is for test fixtures only; empty or whitespace-only collapses the block. |
| `forward_contract` | `ForwardContract` | No | `ForwardContract()` | Typed forward-pass contract from the same YAML. Rendered into the legacy `{TASK_BACKGROUND}` block and into `proposing_stage.md`'s `{forward_contract}` placeholder. Deliberately NOT expanded into the comparison or causal stages. All-empty default is for test fixtures only. |
| `previous_failures` | `list[str]` | No | `[]` | Failure feedback from earlier proposal attempts, rendered under `## Previous Failed Proposals`. The native workflow appends one entry per failed proposal attempt: the final validator rejection or node error (e.g. `Node error: ValueError: Code generation failed after N attempts ...`), followed by an `Earlier implementation attempts for this proposal failed validation (oldest first):` block when earlier implementation attempts were rejected; implementor repair errors travel inside the implementor's message (`Earlier attempt errors (oldest first):`). An implementor repair exhaustion carries its cause and only the source lines its final error names, never the assembled source (#1554, boundary `proposal.failure_cause`). Tuner physical rejections are seeded as `[PHYSICAL REJECTION]` entries. In the legacy reasoning prompt each entry is the numbered item `  <n>. <entry>`; a multi-line entry has its non-blank continuation lines indented under the item text (#1555, boundary `proposal.failure_entry_layout`, entered only for multi-line entries; `agent/prompt_templates/proposal/previous_failures.py`). The pipeline stages pass the list verbatim inside their JSON context. See `workflows/proposal_failure_feedback.py` and `agent/prompt_templates/attempt_history.py` (#1538). |
| `recent_gate_exhaustions` | `list[GateExhaustionInfo]` | No | `[]` | Gate-exhaustion summaries from the most recent up-to-3 tuner iterations, oldest first. Iterations whose tuner produced no gate exhaustions are skipped. Lets the proposer learn from prior tuner-side gate failures. |
| `recent_trial_validity` | `list[TrialValidityFeedback]` | No | `[]` | **V20 PR D (D-C6)** — up to the last K iterations that produced NO HealthGate-valid trial winner, oldest first. Sparse: iterations with a valid winner contribute nothing, so a healthy chain leaves this empty and the prompt block is suppressed. Distinct from `recent_gate_exhaustions` (budget exhaustion) — these trials RAN and then failed their scientific gates. |

## Output

**Schema**: `ProposalOutput` in `agent/schemas/proposal.py`

| Field | Type | Description |
|---|---|---|
| `model_name` | `str` | Short, unique, snake_case identifier for the proposed model (e.g. `attn_unet`, `dilated_rnn`). MUST NOT clash with `existing_model_types`. |
| `output_type` | `Literal["classifier", "regressor"]` | The output representation this proposal commits to — an **independent design dimension** from the backbone and the loss family (V21 PR A). `classifier` → `[B, 256, T]`, legal losses `ce`/`focal`/`focal_cw`. `regressor` → `[B, T]`, legal loss `smooth_l1`. **Never inferred from `loss_type`** — the pair is checked by `validate_output_loss_compatibility` in `ml_models/models_format_sandbox.py`, which is the single production authority and is consumed by both the built-in path (`ExperimentConfig`) and the generated-plugin path (`TidmadSandbox._validate_configs`). Transported verbatim to `ImplementorInput.output_type`, which decides the emitted `PLUGIN_OUTPUT_TYPE`. Defaults to `classifier` for legacy reads only. |
| `model_description` | `str` | One paragraph plain-English description of the architecture and why it is expected to improve on the current best. Read by `ml_model_implementor`. |
| `mathematical_definition` | `str` | Precise layer-by-layer specification: layer types, dimensions, activation functions, skip connections, etc. Must be concrete enough for an LLM to implement directly. Read by `ml_model_implementor`. |
| `motivation` | `str` | Why this specific architecture addresses the bottlenecks. References `take_home_message` directly. |
| `expert_advice` | `ExpertAdvice` | Structured guidance for `ml_hyperparameter_tune_agent`: safe starting hyperparameter ranges, known failure modes, exploration focus areas. Read by the downstream tuner. |
| `baseline_config` | `dict[str, Any]` | A safe, moderate starting configuration for this architecture. Conservative param count + GPU memory footprint suitable for initial trial-mode training. |
| `inherited_components` | `list[InheritedComponent]` | Architectural primitives carried over from past winning runs (copied from the `DiscoveryMemo`). The validator checks each claimed component actually appears in the generated source. Carries `source_type` (`experiment` / `external_agent` / `human`) + `source_id`. |
| `falsifiable_prediction` | `FalsifiablePrediction \| None` | The numerical prediction from the `DiscoveryMemo`. Evaluated by the next iteration's interpretation agent (SOTA-based) to determine if the hypothesis was confirmed, partial, or refuted. |
| `proposed_vocab_links` | `list[ProposedVocabLink]` | Feature→capability link hypotheses from the `DiscoveryMemo`. Evaluated across iterations; confirmed links get promoted to `VocabEntry.related_to`. |
| `proposed_vocab_candidates` | `list[dict[str, str]]` | New feature/capability candidates from the comparison or reasoning stage. Each entry is `{"name", "kind" (feature\|capability), ...}`. |
| `proposed_discoveries` | `list[VocabEntry]` | New `kind="discovery"` vocabulary entries the proposer suggests. Empirical findings expressed as sentences. Added to `runtime_vocab` after the next interpretation pass. |
| `memo_consistency_notes` | `list[str]` | Inconsistencies the proposing stage noticed between the `DiscoveryMemo` and what's physically implementable. Empty = no issues. |
| `parameter_count_estimate` | `int \| None` | LLM-emitted estimate of the total trainable parameter count for `baseline_config`. Consumed by the proposer's static time advisory, never a parameter-count ceiling. |
| `preflight_estimated_minutes` | `float \| None` | Pre-flight static-formula wall-time estimate (minutes) for `baseline_config`, evaluated against the active time budget. |
| `preflight_factor` | `float \| None` | `preflight_estimated_minutes / active_budget_minutes`, rounded to 3 decimal places. `≤ 1.0` = predicted to fit; `> 1.0` = a labeled `PREFLIGHT_ADVISORY` note is appended to `memo_consistency_notes` (C1, 2026-07-30: the estimate is `static_uncalibrated` provenance and ADVISORY ONLY — it never triggers rejection or revision). C8b (2026-07-30): the note is emitted on the SHARED `RuntimeDecisionPolicy` decision (`phase="proposal"`), not on a private `factor > 1.0` comparison; the deciding policy identity is appended to the note, and a REJECT/ABORT at this stage raises `AssertionError` rather than silently rejecting a proposal. |

## CLI usage

```bash
.venv/bin/python src/nodes/ml_model_proposal_agent/ml_model_proposal_agent.py \
    --workspace ./siderius_workspace \
    --run_name v1 \
    --task_composition configs/task_composition/quickstart.yaml \
    --data_dir ./siderius_workspace/quickstart_data \
    --provider gemini \
    --model_id gemini-3.1-flash-lite-preview
```

The CLI reads `{workspace}/interpretation_{run_name}.json` (the upstream interpretation agent's output), builds a **legacy-mode-only** `ProposalInput`, runs the agent, and writes `{workspace}/proposal_{run_name}.json`.

**Limitations of standalone CLI use** (compared to workflow-driven use):

- **Legacy mode only** — the CLI does not construct a `reasoning_pipeline`, so pipeline mode never engages. To exercise pipeline mode, drive the node from `workflows/model_exploration.py`.
- **No external-agent contributions** — `expert_context`, `agent_cards`, `mindset`, `vocab_seed` all default to empty. The CLI cannot pipe in literature-review findings.
- **No hardware context / VRAM budget / time budgets** — the pre-flight time-gate falls back to deterministic priors.
- **No `previous_failures` / `recent_gate_exhaustions` retry signal** — each CLI invocation is a fresh attempt.

### CLI arguments

| Argument | Type | Default | Description |
|---|---|---|---|
| `--workspace` | `str` | `./siderius_workspace` | Root directory for reading `interpretation_{run_name}.json` and writing `proposal_{run_name}.json`. |
| `--run_name` | `str` | `v1` | Filename suffix shared across the chain (interpretation, proposal). |
| `--provider` | `str` (`gemini` \| `openai`) | `DEFAULT_LLM_PROVIDER` (`openai`) | LLM provider for both calls. The CLI supplies no `reasoning_pipeline`, so it always runs legacy two-call mode on this one route. |
| `--model_id` | `str` | `None` | Specific model id passed to the provider. `None` selects the provider's default model (`default_model_for_provider`). |
| `--task_composition` | path | required | Task-composition manifest supplying the scientific contract. |
| `--data_dir` | path | required | Physical data root bound for the selected task composition. |

## Python API usage

```python
from nodes.ml_model_proposal_agent.ml_model_proposal_agent import MLModelProposalAgent
from agent.schemas.proposal import ProposalInput
from agent.schemas.proposer_evidence import build_proposer_evidence
from agent.schemas.storage import StorageConfig, LocalStorageConfig

inp = ProposalInput(
    # The ONE projection authority. Production callers get this from the
    # protocol; a direct caller builds it the same way, from the same shape.
    interpretation_evidence=build_proposer_evidence(interp_output.model_dump()),
    existing_model_types=["punet", "wavenet", "fcnet"],
    constraints=["VRAM < 10 GB", "params < 50M"],
    storage=StorageConfig(
        backend="local",
        local=LocalStorageConfig(workspace="./workspace", run_name="iter_001"),
    ),
    # Optional — pipeline mode + external-agent channels:
    reasoning_pipeline=reasoning_pipeline_config,
    expert_context=external_findings,      # from ml_literature_review et al.
    agent_cards=external_agent_cards,
    mindset="exploit",
    vocab_seed=runtime_vocab,
    # Pre-flight time + VRAM gate:
    is_trial=True,
    trial_time_budget_minutes=20.0,
    vram_budget_gb=8.0,
    hardware_context=hw_ctx,
    data_dir="/home/klz/Data/TIDMAD",
)

agent = MLModelProposalAgent(provider="gemini", model_id="gemini-3.1-flash-lite-preview")
output = agent.run(inp)  # -> ProposalOutput
```

The constructor accepts `bridge_factory` (test injection — defaults to `LLMBridge`) and `max_retries` (defaults to `None`, infinite quota retry per project policy). Stage overrides such as `comparison_provider` and `reasoning_model_id` are resolved by the node's [stage routing contract](#stage-model-routing).

## Storage outputs

- **Proposal JSON**: `{storage.local.workspace}/proposal_{run_name}.json` — the validated `ProposalOutput` dumped at the end of `run()`. The workflow does NOT read this back — downstream nodes receive data through the protocol functions in memory. This is the audit log for the iteration.
- **Debug proposing-prompt dump** (optional): when `debug_dump_proposing_prompt_path` is set, pipeline mode writes the rendered proposing-stage system prompt to that path before calling the LLM. Used by Checkpoint P offline prompt audits.

## Key behavioral notes

- **Custom-loss offers are task-compatible, not merely loadable.** A composed
  invocation filters registry metadata against the task's immutable
  prediction/target applicability snapshot. Missing, malformed or mismatched
  entries are unavailable with named reasons; the system prompt, user prompt
  and Branch-B output validation consume the same inventory. Uncomposed legacy
  discovery is unchanged.

- **One interpretation reader, and it is typed (Step 10 / P3).** The node used
  to receive `ProposalInput.interpretation: dict[str, Any]` — the upstream
  node's ENTIRE `model_dump()` — and mine it with `.get()` in two independent
  readers: the production pipeline and the legacy/standalone renderer. Nothing
  declared what the proposer consumed, so the two drifted onto fields the other
  never saw, and every new evidence field had to be wired into both. Now a
  single `build_proposer_evidence(mapping)` projection produces
  `ProposerInterpretationEvidence`, and the pipeline, the legacy adapter and the
  helpers all read that one value. The raw dict field and the dead
  `per_model_score_tables` typed mirror (which had zero readers) are REMOVED, so
  a bypass has no input to read. An executable census keeps the count of raw
  interpretation reads in the proposer's modules at **zero**.
- **The node is decomposed.** `ml_model_proposal_agent.py` + `.md` are the
  PUBLIC surface; `evidence_rendering.py` is PRIVATE and owns proposer
  prompt-evidence rendering — the 18-key `interpretation_summary` serializer,
  the HealthGate block, the legacy interpretation section, and the D1/D2
  grammar renderers. Production code outside the node must not import it;
  `_COMPATIBILITY_REEXPORTS` in the main module is scaffolding for existing
  importers and `mock.patch` targets, not contract.
- **The prompts state the run's metric direction (Step 10 / P3, D1/D2/D3).**
  The comparison and causal stage templates carry a `{metric_context_block}`
  that names the run's golden metric and which direction is better, rendered
  from the DECLARED `metric_identity` through the one direction authority
  (`MetricOrder.direction_words`) — never inferred from a metric name, a sign or
  a task. The causal stage's `falsifiable_prediction` example is rendered on
  that direction: under `higher` it reproduces the historical literal exactly
  (`1.5 → 2.5`, threshold `1.2`); under `lower` it inverts (`1.5 → 0.5`,
  threshold `1.8` — ABOVE current, the refuted side). The block also states what
  `threshold_for_refutation` MEANS in this run's direction, which Gate 1 showed
  is not inferable from the numbers alone. `comparison_stage.md` rule 7 defines
  SOTA as BEST under the stated direction, not the largest number. When the run
  declares NO usable identity, all three surfaces render the canonical
  `metric direction unavailable / metric_spec absent` absence: no direction
  words, no numeric example, and an explicit instruction to make no ranking
  claim. The proposing stage declares neither placeholder — it neither ranks nor
  authors a prediction. **The legacy path carries none of this**: it authors no
  prediction at all, and its prompt bytes are preserved.
- **Secondary metrics are NOT proposer evidence.** A task's observational
  secondary metrics (Step 10 / P2b) are deliberately absent from the typed
  evidence and from every proposer prompt — no raw values, no refusals, no
  runtime diagnostics. A second, differently-directed number beside the one
  being optimised invites a trade-off that observational metrics must never get.
  Secondary science reaches the proposer only through the interpreter's
  synthesized `key_findings` / `take_home_message`.

- **`[HEALTHGATE EVIDENCE]` block (V19 PR 3, flag-gated).** When `enable_structured_health_feedback=True`, `evidence_rendering.render_healthgate_evidence_block()` renders ONE bounded block — delivered on BOTH execution modes: in legacy 2-call mode it is spliced into `_build_reasoning_prompt`; in the production 3-stage pipeline it renders through the `healthgate_evidence_block` template variable into `proposing_stage.md` (the JSON-emitting final stage — the same mechanism and placement as the §14.N `recent_gate_exhaustions_block` variable; the earlier stages deliberately do not receive it, avoiding duplicated context). The block is built from the deterministic interpretation fields (`per_model_round_health_counts`, `per_model_collapse_fingerprints`, `collapse_fingerprint_history`) — never from `key_findings` or any LLM prose. Per model (grouped exactly as the interpreter grouped them, nothing unlabelled): this-iteration validity counts and fingerprints, then retained history with retained-window occurrence counts (stored history is post-retention, so bucket sums ARE window counts — lifetime totals never render), absolute iteration tags, a "Representative observation:" line for the entry-level raw metrics, and bounded source experiment ids. Ends with six behavioral rules (no fingerprinted repeat without a named mechanism; the mechanism must change actual configuration; invalid high score = failure; no inappropriate avoidance; no cross-model transfer; no unsupported use-claims). Legacy interpretations (fields absent) and empty evidence render NOTHING — no empty heading. A malformed history entry now fails EARLIER, at the typed projection boundary rather than at render time (Step 10 / P3); `ValidationError` subclasses `ValueError`, so the caller-visible failure class is unchanged. The block renders AFTER and visibly separate from `[RECENT GATE EXHAUSTIONS]` — a different failure family (abort-class resource failures), whose rendering is byte-identical pre/post PR 3.

> **Experimental status (V19 PR 3, final).** This optional feature is
> fully implemented and operationally validated, but no universal
> performance-improvement claim is made. A controlled 40-sample
> descriptive evaluation (Control vs Treatment, 4 scenario families)
> found more precise evidence grounding in some scenarios (exact gate
> and fingerprint naming, supported feedback-use claims), no primary
> behavioral improvement under the tested fixtures, and no observed
> safety regressions in either arm. Its effect is context-dependent —
> do not assume improvement without task-specific evaluation. The
> default remains OFF; enabling it on an existing default-OFF
> workspace is rejected by the run-invariants lock — use a new
> workspace.
- **Two execution modes auto-selected by `reasoning_pipeline.stages`.** Legacy mode (2 calls: `generate_text` reasoning → `generate` commit JSON) is the historical default and what the CLI exercises. Pipeline mode (3 stages: comparison → causal reasoning → proposing) engages when `reasoning_pipeline` has any enabled stage and is what the workflow uses in production. Both modes converge on the same `ProposalOutput` schema.
- **Pre-flight ADVISORY (C1, 2026-07-30 — the former revision loop is REMOVED).**
  After the commit/proposing call, the proposer runs the static-formula
  wall-time estimate (`estimate_proposal_time`) against the active time budget.
  When typed task/workflow parameter rules exist,
  `nodes/ml_model_proposal_agent/parameter_rules.py` resolves exact values
  into the effective `baseline_config` before `ProposalOutput` validation and
  preflight. Supplied values under range/allowlist/predicate rules are checked;
  omitted non-exact tuner knobs are deferred. `model_config` rules are judged
  against the proposed `model_name` (`resolve_proposal_baseline_config(...,
  proposed_model_type=...)`, which both proposer construction sites pass),
  never a template base `model_type` in the baseline. Because that model has
  no config class before implementation, its target and boolean-value checks
  are left to the tuner. `proposed_model_type` is optional for external
  callers; `None` means the proposed model is not known yet and defers the
  same checks. The prompt shows these typed
  declarations. With no rules, raw proposal parsing and prompt bytes remain
  unchanged. This prevents an exact experiment-owned temporal dimension from
  being absent at preflight without inventing a task default. The estimate
  remains `static_uncalibrated` and advisory only: a non-`ALLOW` runtime-policy
  projection produces a labeled `PREFLIGHT_ADVISORY` note (confidence=low,
  blocking_eligible=no, including a warning not to infer a parameter-count
  ceiling and the deciding policy identity), never a revision or rejection. A task without the
  TIDMAD topology priced by this legacy formula returns `applicable=False`;
  the proposer records `PREFLIGHT_SKIPPED` and continues. A draft without a
  declared temporal dimension raises `SegmentationDimensionUnavailableError`
  in the estimator; `_run_preflight_check` records `PREFLIGHT_SKIPPED` with
  the exception type and reason and returns `None`, allowing both legacy and
  pipeline proposals to return with unset preflight fields. This narrow
  advisory-boundary catch does not change estimator requirements: invalid
  dimensions and unexpected exceptions still propagate. Memo notes are persisted
  in `ProposalOutput` and research history, but the implementor protocol does
  not forward them and the interpreter reads selected previous-proposal fields
  rather than rendering the full object. The skip note adds no prompt bytes
  through these consumers. Blocking runtime
  authority belongs to measured evidence via the shared policy (C4/C8);
  structural validation retries (`_MAX_PROPOSING_RETRIES=2`) are unchanged.
  `ProposalOutput._validate_baseline_segmentation_size` uses the shared typed
  `implementation_template_config` owner before `_run_preflight_check` at both
  parse sites, after parameter-rule resolution. Model key presence wins over
  the legacy `train_config.segmentation_size` alias, even when null (no default).
  Effective segmentation rejects bool, non-int, zero and negatives; dataset
  divisibility applies to the effective alias value too. Model batch takes
  precedence over train batch then the existing generic default 1; positive
  numeric strings/integral floats normalize in the consumption projection,
  bool/null/malformed values refuse before repair exits. Raw model/alias values
  and omissions retain their serialization. Populated `model_name` reuse skips
  generated batch and train alias checks; registered schemas own those values.
  Model-section segmentation keeps its existing global check.
  `ProposalOutput._validate_supplied_training_config` validates every supplied
  `train_config` object through `TrainConfig`, including `batch_size`, `epochs`,
  `drop_last` and schedule cross-field constraints. The owner's coercion rules
  include rejecting boolean integer counts (`epochs`, `batch_size`);
  normalized supplied values replace raw values before advisory use.
  Omitted sections/fields remain omitted, extension keys remain intact, and
  explicit null/non-object training sections refuse. Unknown generated model
  architecture fields retain the implementation contract; no registered model
  constraints are invented for them.
  Pipeline validation failures enter `proposing_stage_errors` and retry only
  the proposing stage; legacy mode raises `ValidationError` without an inner
  repair loop. Missing segmentation remains permitted by the schema and takes
  the typed advisory skip above when no model default supplies it. Regression
  coverage in `test_preflight_advisory.py` checks repair-prompt delivery and
  that estimation sees only the corrected draft, not merely schema rejection.
  `test_supplied_training_config.py` covers training repair, legacy refusal,
  coercion transport and omission preservation. Valid normalized proposals keep
  existing prompt bytes; newly refused drafts add the existing structural-error
  feedback to retry prompts. The schema source change updates the rendering
  assembly identity even without template changes.
- **Causal-reasoning minimum-boldness retry** (`_MAX_REASONING_RETRIES=1`). In pipeline mode, the causal-reasoning stage emits a `FalsifiablePrediction` with a `boldness` score. If the score falls below the configured minimum, the stage retries ONCE with a "be bolder" nudge. This is independent of the pre-flight loop.
- **Citation discipline** (`_check_citation_discipline`). The reasoning stage's output is checked for valid `source_ref` values: each ref must correspond to an entry in `expert_context` or `agent_cards`. Invalid refs (hallucinated citations) trigger an error message appended to the next attempt's prompt.
- **Inherited-component source format**: causal and proposing prompts include examples of the existing `InheritedComponent` contract: bare model types for experiments, and supplied `prefix:identifier` references for external agents or humans. Examples are not permission to invent sources. The existing schema validation and causal-stage correction path remain authoritative.
- **Task-background block in all three pipeline SYSTEM prompts** (PR 01b / S1-C). Each stage's base template (`comparison_stage.md`, `causal_reasoning_stage.md`, `proposing_stage.md`) carries `{task_background_block}` exactly once, immediately before its `## Your task` heading, in BOTH `explore` and `exploit` modes. It is filled from `inp.task_description` by `_render_pipeline_task_background()`, which delegates to `_render_task_background()` with an EMPTY `ForwardContract` — so the `Background on the task:` label has exactly one authority in the codebase and the forward contract is NOT duplicated into stages 1-2 (the proposing stage renders it separately through its own `{forward_contract}` placeholder). An absent or whitespace-only description collapses the block to `""`, leaving the rendered prompt byte-identical to the pre-JOIN template. The description authority is `configs/task_config.yaml` via `load_task_config()`; the workflow injects it at the proposer call site, and the standalone CLI loads it in `main()`. Before this PR the value was transported into `template_vars` and consumed by no template — the comparison and causal stages, which choose the architecture family, received no task framing at all.
- **Configured time budgets in every request.**
  `agent/prompt_templates/proposal/budget_context.py` renders Trial and Formal
  minutes independently from `ProposalInput`, including explicit missing-value
  text. The block leads legacy reasoning and commit requests, initial pipeline
  stages, boldness retries, causal corrections and proposing retries. Comparison
  corrections retain the original request. It is outside the clamped prior-stage
  output, and commit does not depend on reasoning text repeating the values.
  This context adds no model-size target, tuning permission or training feature.
- **Pipeline user prompt order.** Configured time budgets precede the existing
  context: cold-start banner (initial stages only), hardware and data-scope blocks
  where present, constraints, external contributors, expert context, candidate
  markdown plus accumulated JSON, then vocabulary for reasoning stages. Proposing
  retains its existing omission of data-scope and vocabulary blocks. An explicit
  rendering provider that returns an empty budget block leaves the other blocks
  and their separators unchanged.
- **Mindset overrides `_explore.md` / `_exploit.md` fallback.** When `mindset` is set, it replaces the default exploration/exploitation hint block at `{# EXPLORATION_MODE_BLOCK #}` in the causal-reasoning prompt. This is how the workflow signals "explore more / exploit more" without editing prompt files.
- **Auditing helper for tests.** `_audit_proposer_components(...)` (used by `tests/unit/agent/ml_model_proposal_agent/`) returns a 10-key components dict mirroring `bridge.generate(...)` inputs — for verifying prompt assembly in isolation without firing an LLM call.
- **Duplicate-name guard.** If the LLM proposes a `model_name` already in `existing_model_types`, `run()` raises `ValueError` immediately — no retry, no fallback. The workflow is expected to vary constraints or seed prompt on the next attempt.

## Stage-owned vocabulary validation

`stage_validation.py` owns selection and validation of vocabulary that earlier
stages contribute to the final `ProposalOutput`. Its `TypeAdapter` instances use
that output schema's field annotations, including existing nested validators.
The helper returns accepted raw values; it does not serialize defaults or normalized
values into the accumulated stage response. Final output validation remains the
conversion boundary.

| Source | Consumed content | Correction owner |
| --- | --- | --- |
| `comparison.proposed_vocab_links` | Final link hypotheses | Comparison |
| `comparison.proposed_vocab_candidates` | Feature/capability candidates and discovery entries | Comparison |
| `causal_reasoning.proposed_vocab_candidates` | Feature/capability candidates and discovery entries | Causal reasoning |

Entries with `kind="discovery"` become `proposed_discoveries`; a stage's separate
`proposed_discoveries` key is not consumed by this assembly. Non-dict entries and
unconsumed kinds retain their previous ignored behavior. Unknown link statuses
retain `ProposedVocabLink`'s existing normalization to `proposed`.

Comparison JSON is checked before downstream stages consume it. On invalid consumed
content, only comparison is called again, with the same system prompt, its previous
response and focused field errors. `_MAX_COMPARISON_CORRECTION_RETRIES=2` bounds
these calls. Each replacement is checked before it is accepted.

Causal vocabulary is checked in the existing causal-owned validation pass, after
any boldness retry. It shares `_MAX_CAUSAL_CORRECTION_RETRIES=2` with citation and
prediction repairs; there is no additional per-field retry allowance. A vocabulary
repair sees the latest invalid causal response, including one returned by an
earlier correction. The existing causal-field correction prompt remains unchanged
when that is the only failing contract.

From the second correction on, the comparison and causal correction requests
append `Earlier responses also failed validation (oldest first):` after the
current error, listing every earlier rejected response's error (response 1 is the
stage's original output; identical errors share one line). Exhaustion raises a
stage-naming `RuntimeError` with field diagnostics, followed by the same block,
before the proposing stage is called (#1553). The block is rendered by
`stage_validation.earlier_response_errors` through
`agent.prompt_templates.attempt_history` (boundary
`proposal.failure_attempt_history`); a first correction and its single-error
exhaustion text are unchanged. Proposing retries still own only proposing-controlled
errors; a new proposing response cannot replace the earlier stage's injected
vocabulary. No accepted response gains an LLM call. Disabled, custom and text
stages keep their existing behavior; legacy two-call mode does not enter this path.
A corrected invalid response may alter subsequent scientific content, so recovery
is not a claim of an identical trajectory to the formerly failed run.

Compatibility coverage includes six frozen pre-change successful traces, comparing
complete system/user prompts, call labels and final serialized output (excluding
only the random `candidate_id`). The fixture records its baseline revision; it is
not regenerated by the tests. Node-level regressions cover both owners, all three
vocabulary carriers, malformed containers, exhaustion and repairs that introduce
another invalid field. Existing causal, boldness, pipeline and prompt goldens remain
separate regression coverage. This establishes scoped deterministic compatibility,
not recovery of every original scientific provider request.

## Dependencies

- **LLM**: up to two distinct call signatures, all via `LLMBridge`:
  - **Legacy mode** — `bridge.generate_text(...)` for reasoning (free-form) + `bridge.generate(...)` for commit (strict JSON via `ProposalOutput.model_validate`). Exactly one reasoning call + one commit call per run (C1: the pre-flight revision loop is removed; a schema-violating commit still raises immediately, unchanged).
  - **Pipeline mode** — reasoning stages use `bridge.generate(...)` by default (`output_mode="json"`), or `bridge.generate_text(...)` when explicitly configured as text. Proposing always uses JSON. Vocabulary correction calls use `bridge.generate(...)` and count in the bounded owner-stage retry limits described above.
- **GPU**: not required for the proposer itself. LLM calls are remote and the
  pre-flight wall-time result is a static advisory estimate by default; it is
  not a measured GPU admission check. A caller may supply hardware context for
  reporting, but this documentation does not claim a real-task warmup or
  scientific qualification.
- **External services**: none directly. Depends on the upstream interpretation file (in CLI mode) or on the upstream protocol (in workflow mode). The pre-flight time-gate uses `execute_tools.dataset_config.TIDMAD` for shape priors and optionally `core.hardware_context` for live GPU manifest.

- **`[RECENT TRIAL VALIDITY]` block (V20 PR D, D-C6).** Rendered by `_format_recent_trial_validity_block()` when `recent_trial_validity` is non-empty, and delivered on **BOTH** execution modes — spliced into `_build_reasoning_prompt` in legacy 2-call mode, and through the `recent_trial_validity_block` template variable into `proposing_stage.md` in the 3-stage pipeline. Both are required: Gate 1 caught a wiring that reached only the pipeline while the real call took the legacy branch, so the evidence never reached the model — the mirror image of the P3-V1 defect above. The block transports FACTS the gate system already recorded (record identities, which blocking gates failed, reasons, measured metrics, and what could not be established) and prescribes NO remedy: what a metric implies is the planner's judgement, and task-specific advice here would be wrong for the next task. It keeps distinct what a generic 'trial failed' string would collapse — execution failure (evidence ABSENT), gate invalidity (evidence NEGATIVE), validity unknown (the gates could not judge), measured infeasibility (a declared constraint rejected a complete evaluation, #1527: the count line appends `, N infeasible` and the outcome line `infeasible=(<violated constraint details>)`, both only when present), and a formal round skipped for no valid winner versus skipped on the ordinary budget. Empty list renders NOTHING, so a healthy chain's prompt is byte-identical to pre-PR-D.

## Continuous contracts in the legacy commit prompt

The legacy reasoning/commit route derives available output forms from the same
Model-I/O authority used by candidate probes. A continuous contract without a
class alphabet renders regressor guidance; it does not attempt to construct a
classifier shape or invent a class count. Categorical contracts keep their
classifier/regressor guidance. An actual classifier candidate against a
continuous contract remains invalid. This changes prompt preparation only;
provider selection, call count, schemas and proposal validation are unchanged.

### Failed Formal evidence across iterations

When Formal attempts exist but no Health-valid Formal candidate exists, the tuner emits `formal_validity_feedback`: model identity, counts distinguishing execution failure from negative/unknown Health evidence and from measured infeasibility (`infeasible_count`, with each outcome's `constraint_violations`; both omitted when empty, #1527), and the last eight factual outcomes. The classifier is shared with Trial feedback; Formal records are never relabeled Trial. The no-records manifest and typed resume path retain this summary without restoring the model, weights, plugin, score or incumbent. The workflow forwards the most recent three summaries to interpretation and both proposer paths. A cold start with failed Formal evidence means no valid incumbent, not no previous experiment. Existing healthy runs and manifests without this optional field remain supported. No task-specific remedy is inserted.

### Observed prediction references

The framework stamps `observed_prediction_reference` after either proposal
route, before returning or saving the proposal. It comes only from the typed
interpretation's best valid score and matching primary metric identity. An LLM
cannot author this reference. Cold starts, missing valid observations, and
unrecognized prediction metrics have no reference: `current_value` and
relative `boldness` are null, and relative-boldness enforcement is skipped.
Absolute predictions remain permitted. Grounded predictions are revalidated;
a no-change prediction is corrected by the causal stage's existing retry.


## Explicit rendering profiles

Stage system prompts load templates through `proposal.template` and append training guidance through `native_training.appendix`. The configured time-budget block uses `proposal.time_budget_context`. An explicit run-scoped rendering profile may replace these text boundaries, including returning an empty budget block for a qualified historical request. Stage orchestration, vocabulary validation and correction budgets remain native; selecting old text does not bypass current validators.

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

## Implementation-bound model defaults

Both live proposal modes validate `ProposalOutput` with
`context={"implementation_bound": True}` after resolving declared parameter
rules. `agent/schemas/generated_model_config.py` owns the generated architecture
default contract and the scalar predicate shared with implementation/validation.

Only a populated `baseline_config.model_config.model_name` selects registered
model reuse. `model_type` alone does not select that route, even if its value is
a built-in registry key. Without reuse, architecture defaults must be individual
`int`, `float` or `bool` values. Routing identifiers and template-owned
`segmentation_size`/`batch_size` retain their existing authorities. Train/loss
configuration is not recursively restricted. No coercion, flattening or dropping
of architecture values is performed.

The existing `proposer.parameter_rules` rendering boundary explains this native
contract to pipeline stages and both legacy requests. The pipeline sends schema
errors back through its existing proposing correction loop; legacy mode raises
without adding a new retry. Historical `ProposalOutput` records remain readable
without the live context, but `MLModelImplementor.run` independently enforces the same
contract before any generation call, including for fixed plans and direct callers.
Explicit experiment-owned historical renderers may preserve prior text; they do
not disable execution validation or authorize mutation of old workspace locks.

## Generated-name collision and registered reuse

Both live routes pass `existing_model_types` and the current model registry names
to `ProposalOutput.validate_model_name_availability` after baseline parameter
rules are resolved and the schema is validated. A
name already used by the workflow is refused for new generation. The documented
Branch B exception is accepted only if the effective nested
`baseline_config.model_config.model_name` equals the proposal's top-level name
and is present in the registry. A different registered name cannot authorize
colliding with another model's name. Registry membership validation continues
to reject phantom reuse, including when the top-level name is otherwise unused.

Legacy refusal and pipeline structural-correction limits are unchanged. Archive
deserialization without live context stays supported; it does not authorize a
new run. This change enforces the existing reuse exception and does not rewrite
historical prompt templates or expand registered configuration capabilities.


The live availability check first applies the shared generated-artifact component
rule from `core/generated_artifact_name.py`. Empty names, dot components, either
separator, colons and Unicode control characters are refused through the existing
retry feedback. Names are never sanitized. The workflow independently repeats
this check before name-derived attempt renaming and tuning directory creation,
including operator-supplied fixed plans; archival decoding remains permissive.

### Native output record encoding

The native output writer delegates to `core.record_encoding` for versioned
strict JSON, preserving typed non-finite floats. Load with the output schema's
`model_validate_json`; legacy unversioned records remain supported. The
[core contract](../../core/core-contract.md#versioned-non-finite-record-json-issue-1111)
owns metadata, legacy projection and digest impact. Legacy records may contain null where a float was non-finite. New native output
and `LocalRecorder` writes preserve that float through the versioned encoding.

### Conditional loss parameter rules

Rule guidance states conditional loss-field applicability when loss rules are
present; train/model-only and empty-rule prompts keep their prior bytes.
`resolve_proposal_baseline_config` uses shared resolution: dead rules under a
rule-fixed loss type fail, while planner-selected inactive fields are skipped
with log disclosure. Unknown proposal types defer activity. The tuner recomputes
and persists typed attempt receipts; proposal metadata is not receipt authority.

## Persisted proposal compatibility

The supplied-training validator also runs when saved `ProposalOutput` records
are reloaded. `run_one_iteration` fixed-candidate file loading,
`model_exploration` fixed-plan construction, and candidate-worker
`loop_evidence` / `graph_evidence` validation therefore refuse old records
containing invalid training values. This is not an automatic
migration or a live proposer repair: callers must regenerate/correct the invalid
proposal, or replay with its recorded framework revision. Such invalid values
would otherwise fail execution; boolean integer values are additionally refused
instead of silently becoming 0/1. Valid typed records remain compatible.
