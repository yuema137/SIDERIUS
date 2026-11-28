"""Verified authored bodies retain history only on their completed transition."""

import importlib
from pathlib import Path

import pytest

from agent.schemas.health_feedback import CollapseFingerprintHistoryEntry
from agent.schemas.interpretation import InterpretationInput
from tools.candidate_worker import launch_candidate, loop_evidence, training
from tools.candidate_worker.layout import interpretation_input_path

from . import test_graph_training
from .test_finite_loop import loop_request
from .test_finite_loop import loop_tuner as loop_tuner
from .test_graph import initial
from .test_interpretation import interpretation_provider as interpretation_provider
from .test_interpretation import interpretation_request
from .test_native import native_runner as native_runner
from .test_training import training_request as training_request
from .test_training import training_runner as training_runner


@pytest.mark.parametrize("failed", [False, True])
def test_authored_verified_prefix_retains_results_and_collapse(
    prepared, loop_tuner, interpretation_provider, monkeypatch, failed
):
    states, folded = [], []
    original_seed = loop_evidence.initial_history
    interpreter = importlib.import_module(
        "nodes.result_interpretation_agent.result_interpretation_agent"
    )
    original_merge = interpreter.merge_fingerprint_history
    original_fold = loop_evidence.advance_completed_history
    original_tune = training.HyperparamTuningAgent.run

    def seed(*args):
        state = original_seed(*args)
        states.append(state)
        return state

    def merge(previous, observations, iteration, policy):
        # Synthetic typed history at its producer seam, BEFORE normal publication.
        # This does not claim scientific Health evidence or modify committed records.
        result = original_merge(previous, observations, iteration, policy)
        result["linear"] = [
            CollapseFingerprintHistoryEntry.model_validate(
                {
                    "signature": f"collapse-{iteration}",
                    "check_name": "synthetic",
                    "human_readable": "Synthetic typed history witness",
                }
            )
        ]
        return result

    def fold(state, interpretation, proposal, tuning, **kwargs):
        assert state.iteration_results[-1] is tuning
        assert len(state.iteration_results) == len(state.recent_tune_outputs) + 1
        assert (
            state.current_collapse_fingerprint_history
            == interpretation.collapse_fingerprint_history
        )
        assert (
            state.current_collapse_fingerprint_history
            is not interpretation.collapse_fingerprint_history
        )
        if state is states[0]:
            folded.append(tuning)
        return original_fold(state, interpretation, proposal, tuning, **kwargs)

    def tune(self, value):
        raw = original_tune(self, value).model_dump(mode="json")
        if failed:
            raw.update(status="failed", termination_reason="infrastructure_abort")
        return training.HyperparamTuningOutput.model_validate(raw)

    monkeypatch.setattr(loop_evidence, "initial_history", seed)
    monkeypatch.setattr(loop_evidence, "advance_completed_history", fold)
    monkeypatch.setattr(interpreter, "merge_fingerprint_history", merge)
    monkeypatch.setattr(training.HyperparamTuningAgent, "run", tune)
    monkeypatch.setattr(
        test_graph_training,
        "interpretation_request",
        lambda prepared: interpretation_request(prepared, cold_start=False),
    )
    request = loop_request(prepared)
    receipt = launch_candidate(request)
    assert receipt.status == ("failed" if failed else "completed"), receipt.error
    state = states[0]
    if failed:
        assert not folded and not state.iteration_results and not state.recent_tune_outputs
        assert not state.current_collapse_fingerprint_history
    else:
        assert len(folded) == len(state.iteration_results) == len(state.recent_tune_outputs) == 2
        second = InterpretationInput.model_validate_json(
            interpretation_input_path(
                Path(receipt.workspace), "interpret", iteration=2
            ).read_bytes()
        )
        assert second.collapse_fingerprint_history["linear"][0].signature == "collapse-1"
        assert state.current_collapse_fingerprint_history["linear"][0].signature == "collapse-2"
    # Replay uses committed producer records and the same retention owners.
    parent = initial(request).model_copy(update={"run_id": receipt.run_id})
    loop_evidence.verify_loop(request, parent, receipt)
