"""Dual-mode interpretation feedback with explicit synthetic observed evidence.

Only these feedback witnesses opt into pseudo execution by default; original
real-provider modules and their remaining tests retain their real_run marks.
"""

import os
from copy import deepcopy
from typing import Any

import pytest

from agent.schemas.interpretation import InterpretationInput, ModelRunSummary
from agent.schemas.prediction_reference import ObservedPredictionReference
from agent.schemas.proposal import ProposalOutput
from agent.schemas.protocols.ml_result_interp_to_ml_model_propose import local_full_context
from agent.schemas.storage import LocalStorageConfig, StorageConfig
from nodes.ml_model_proposal_agent import MLModelProposalAgent
from nodes.result_interpretation_agent import ResultInterpretationAgent
from tests.helpers.metric_fixtures import shipped_spec
from tests.integration.nodes.test_result_interpretation_agent import (
    _PREVIOUS_PROPOSAL_CONFIRMED,
    _PREVIOUS_PROPOSAL_REFUTED,
    _SEED_PUNET,
    _SEED_WAVENET,
)
from tests.integration.protocols.test_interp_to_propose import _PIPELINE_CFG


def _with_observed_reference(proposal: dict[str, Any]) -> dict[str, Any]:
    """Supply the seed run's synthetic proposal-time observation independently.

    The fixture's wavenet summary records the prior valid score; the authored
    prediction's current_value is not measurement evidence.
    """
    metric = shipped_spec()
    value = _SEED_WAVENET.best_denoising_score
    assert value is not None
    copied = deepcopy(proposal)
    copied["observed_prediction_reference"] = ObservedPredictionReference(
        metric_id=metric.id, direction=metric.direction, value=value
    ).model_dump(mode="json")
    return copied


@pytest.mark.dual_mode
@pytest.mark.parametrize(
    "scenario,actual_score,prev_proposal,expected_outcome",
    [
        ("refuted", -1.509, _PREVIOUS_PROPOSAL_REFUTED, "refuted"),
        ("confirmed", 5.68, _PREVIOUS_PROPOSAL_CONFIRMED, "confirmed"),
    ],
)
def test_interpretation_feedback_loop(
    scenario,
    actual_score,
    prev_proposal,
    expected_outcome,
    tmp_path,
    request,
):
    """F.3 — Dual-mode test for the vocabulary feedback loop.

    Pseudo mode (default): RecordingLLMBridge returns canned per-model
    summaries and synthesis. Prediction evaluation is deterministic —
    the outcome compares the synthetic actual score and prediction against
    the observed proposal-time reference.
    Asserts that discoveries are generated and appear in runtime_vocab.

    Real mode (--real-api-call): runs against the real Gemini API. Skips
    if GEMINI_API_KEY is not set.
    """
    from tests.conftest import make_bridge_factory

    original_proposal = deepcopy(prev_proposal)
    # Proposed model summary with the actual score for this scenario
    proposed_summary = ModelRunSummary(
        model_type="attn_wavenet",
        run_name="adaptive_v1",
        status="completed",
        completed_rounds=3,
        best_denoising_score=actual_score,
        worst_denoising_score=actual_score - 1.0,
        best_config={
            "model_config": {"attn_heads": 4},
            "train_config": {"lr": 1e-4},
            "loss_config": {"loss_type": "focal"},
        },
        round_scores=[actual_score - 1.0, actual_score - 0.5, actual_score],
        round_conclusions=["unstable", "partial recovery", "best achieved"],
        model_description="Wavenet with multi-head self-attention at the bottleneck.",
    )

    inp = InterpretationInput(
        summaries=[_SEED_WAVENET, _SEED_PUNET, proposed_summary],
        previous_proposal=_with_observed_reference(prev_proposal),
        metric_spec=shipped_spec(),
        runtime_vocab=[],
        storage={
            "backend": "local",
            "local": {"workspace": str(tmp_path), "run_name": "test"},
        },
    )

    bridge_factory = make_bridge_factory(request, "result_interpretation_agent")
    agent = ResultInterpretationAgent(bridge_factory=bridge_factory)

    output = agent.run(inp)

    # --- Core feedback loop assertions (both modes) ---

    # Prediction was evaluated (not skipped)
    assert output.prediction_evaluation is not None, (
        "prediction_evaluation is None — feedback loop did not run"
    )

    # Bug 1 regression: actual_value must not be None
    assert output.prediction_evaluation["actual_value"] is not None, (
        "actual_value is None — metric alias not resolved (Bug 1 regression)"
    )

    # Outcome matches expectation
    assert output.prediction_evaluation["outcome"] == expected_outcome, (
        f"Expected outcome={expected_outcome!r}, got {output.prediction_evaluation['outcome']!r}"
    )

    # At least one discovery was generated
    assert len(output.new_discoveries) >= 1, (
        "No discoveries generated — generate_discoveries(order=_STEP09A_ORDER) returned empty"
    )

    # Discovery description contains the outcome label (CONFIRMED / REFUTED)
    first_discovery_desc = output.new_discoveries[0].description
    assert expected_outcome.upper() in first_discovery_desc, (
        f"Expected '{expected_outcome.upper()}' in first discovery, got: {first_discovery_desc!r}"
    )

    # Bug 2 regression: discovery must appear in runtime_vocab
    discovery_entries = [v for v in output.runtime_vocab if v.kind == "discovery"]
    assert len(discovery_entries) >= 1, (
        "No discovery in runtime_vocab — feedback loop broken (Bug 2 regression)"
    )

    # Storage: output file written
    assert (tmp_path / "interpretation_test.json").exists(), (
        "Output file not written — persistence step failed"
    )
    assert prev_proposal == original_proposal, "Shared authored proposal was mutated"

    print(
        f"\n  [{scenario}] outcome={output.prediction_evaluation['outcome']!r} "
        f"actual={output.prediction_evaluation['actual_value']:.3f} "
        f"discoveries={len(output.new_discoveries)}"
    )


@pytest.mark.dual_mode
@pytest.mark.usefixtures("synthetic_dataset_profile")
def test_interp_to_propose_feedback_loop(tmp_path, request):
    """F.5 — Tier 2 dual-mode test: a REFUTED discovery from interpretation
    reaches the proposer's LLM prompt end-to-end.

    Chain:
      ResultInterpretationAgent.run(input with previous_proposal)
        → local_full_context (protocol) → ProposalInput with vocab containing discovery
          → MLModelProposalAgent.run() → proposer prompt contains 'REFUTED'

    Pseudo mode (default): both agents use RecordingLLMBridge. No API calls.
    Real mode (--real-api-call): uses real Gemini API. Skips if key not set.
    """
    from tests.conftest import _is_real_llm
    from tests.helpers.recording_llm_bridge import RecordingLLMBridge

    original_proposal = deepcopy(_PREVIOUS_PROPOSAL_REFUTED)
    if _is_real_llm(request):
        if not os.getenv("GEMINI_API_KEY"):
            pytest.skip("GEMINI_API_KEY not set")

    storage = StorageConfig(
        backend="local",
        local=LocalStorageConfig(workspace=str(tmp_path), run_name="feedback_chain"),
    )

    # Proposed model summary with a bad score → triggers REFUTED outcome
    proposed_summary = ModelRunSummary(
        model_type="attn_wavenet",
        run_name="adaptive_v1",
        status="completed",
        completed_rounds=3,
        best_denoising_score=-1.509,
        worst_denoising_score=-2.509,
        best_config={
            "model_config": {"attn_heads": 4},
            "train_config": {"lr": 1e-4},
            "loss_config": {"loss_type": "focal"},
        },
        round_scores=[-2.509, -2.0, -1.509],
        round_conclusions=["unstable", "partial recovery", "best achieved"],
        model_description="Wavenet with multi-head self-attention at the bottleneck.",
    )

    interp_inp = InterpretationInput(
        summaries=[_SEED_WAVENET, _SEED_PUNET, proposed_summary],
        previous_proposal=_with_observed_reference(_PREVIOUS_PROPOSAL_REFUTED),
        metric_spec=shipped_spec(),
        runtime_vocab=[],
        storage={
            "backend": "local",
            "local": {"workspace": str(tmp_path), "run_name": "feedback_chain"},
        },
    )

    if _is_real_llm(request):
        interp_bridge = None
        propose_bridge = None
        interp_agent = ResultInterpretationAgent(
            provider="gemini", model_id="gemini-3.1-flash-lite-preview"
        )
        propose_agent = MLModelProposalAgent(
            provider="gemini", model_id="gemini-3.1-flash-lite-preview"
        )
    else:
        interp_bridge = RecordingLLMBridge.for_agent("result_interpretation_agent")
        propose_bridge = RecordingLLMBridge.for_agent("ml_model_proposal_agent")
        interp_agent = ResultInterpretationAgent(bridge_factory=lambda **kw: interp_bridge)
        propose_agent = MLModelProposalAgent(bridge_factory=lambda **kw: propose_bridge)

    # Step 1: run interpretation — produces REFUTED discovery in runtime_vocab
    interp_output = interp_agent.run(interp_inp)
    assert interp_output.prediction_evaluation is not None
    assert interp_output.prediction_evaluation["outcome"] == "refuted"
    assert len(interp_output.runtime_vocab) >= 1

    # Step 2: apply protocol — runtime_vocab (with discovery) flows to vocab_seed
    proposal_input = local_full_context(
        interp_output,
        storage,
        reasoning_pipeline=_PIPELINE_CFG,
    )
    assert proposal_input.vocab_seed, "vocab_seed is empty — discovery not passed to proposer"

    # Confirm discovery is in vocab_seed
    discovery_in_seed = any(
        (v.get("kind") if isinstance(v, dict) else v.kind) == "discovery"
        for v in proposal_input.vocab_seed
    )
    assert discovery_in_seed, "No discovery entry in proposal_input.vocab_seed"

    # Step 3: run proposal agent
    propose_output = propose_agent.run(proposal_input)
    assert isinstance(propose_output, ProposalOutput)
    assert _PREVIOUS_PROPOSAL_REFUTED == original_proposal, "Shared authored proposal was mutated"

    # Step 4 (pseudo mode only): assert "REFUTED" appears in a generate() user prompt
    if propose_bridge is not None:
        generate_calls = [
            (call[1], call[2]) for call in propose_bridge.calls if call[0] == "generate"
        ]
        user_prompts = [user for _, user in generate_calls]
        discovery_prompt = next((p for p in user_prompts if "Discoveries" in p), None)
        assert discovery_prompt is not None, (
            "No generate() call contained 'Discoveries' — "
            "vocab discovery not rendered in proposer prompt"
        )
        assert "REFUTED" in discovery_prompt, (
            "REFUTED discovery text not present in proposer prompt — "
            "feedback loop broken end-to-end"
        )
        print("\n  [pseudo] REFUTED discovery confirmed in proposer prompt ✓")
        print(f"  [pseudo] vocab_seed entries: {len(proposal_input.vocab_seed)}")
        print(f"  [pseudo] proposed model: {propose_output.model_name}")
