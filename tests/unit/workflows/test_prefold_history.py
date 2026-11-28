"""Real fixed-loop retention phases, with only node/provider effects doubled."""

import pytest

from agent.schemas.interpretation import InterpretationOutput
from core.chain_state import ChainState
from workflows import model_exploration
from workflows.run_config import WorkflowLaunchConfig

from . import test_model_exploration as native
from .test_model_exploration import workflow_env as workflow_env


@pytest.fixture
def retained_state(monkeypatch):
    states = []
    original = ChainState.from_restored

    def observe(**kwargs):
        state = original(**kwargs)
        states.append(state)
        return state

    monkeypatch.setattr(ChainState, "from_restored", observe)
    return states


def _interpretation(iteration):
    raw = native._make_interpretation_output().model_dump(mode="json")
    raw["collapse_fingerprint_history"] = {
        "punet": [
            {
                "signature": f"collapse-{iteration}",
                "check_name": "synthetic-check",
                "human_readable": "Synthetic history witness",
            }
        ]
    }
    return InterpretationOutput.model_validate(raw)


def _run(env, iterations):
    return native.run_workflow(
        launch=WorkflowLaunchConfig(
            data_dir=env["data_dir"],
            model_types=["punet"],
            source_run_name="v1",
            max_iterations=iterations,
        ),
        workspace=env["workspace"],
        run_name="prefold",
    )


@pytest.mark.parametrize("abort_iteration", [1, 2])
def test_fixed_abort_retains_before_capture_without_completed_fold(
    workflow_env, retained_state, monkeypatch, abort_iteration
):
    outputs, interpretations, captured = [], [], []

    def interpret(value):
        if interpretations:
            assert (
                value.collapse_fingerprint_history
                == interpretations[-1].collapse_fingerprint_history
            )
        result = _interpretation(len(interpretations) + 1)
        interpretations.append(result)
        return result

    def tune(value):
        state = retained_state[0]
        assert (
            state.current_collapse_fingerprint_history
            == interpretations[-1].collapse_fingerprint_history
        )
        raw = native._make_tune_output(model_type=value.model_type).model_dump(mode="json")
        if len(outputs) + 1 == abort_iteration:
            raw.update(
                status="failed",
                termination_reason="infrastructure_abort",
                all_records=[],
                completed_rounds=0,
                best_denoising_score=None,
                best_formal_denoising_score=None,
            )
        output = native.HyperparamTuningOutput.model_validate(raw)
        outputs.append(output)
        return output

    original = model_exploration._capture_historical_source_for_analysis

    def capture(*args):
        assert retained_state[0].iteration_results == outputs
        assert all(
            a is b for a, b in zip(retained_state[0].iteration_results, outputs, strict=True)
        )
        captured.append(len(outputs))
        return original(*args)

    workflow_env["interp"].return_value.run.side_effect = interpret
    workflow_env["tune"].return_value.run.side_effect = tune
    monkeypatch.setattr(model_exploration, "_capture_historical_source_for_analysis", capture)
    results = _run(workflow_env, 3)
    state = retained_state[0]
    assert results == outputs and len(results) == abort_iteration
    assert captured == list(range(1, abort_iteration + 1))
    assert len(state.recent_tune_outputs) == abort_iteration - 1
    assert (state.previous_proposal_data is None) == (abort_iteration == 1)
    assert (
        state.current_collapse_fingerprint_history
        == interpretations[-1].collapse_fingerprint_history
    )
    assert (
        state.current_collapse_fingerprint_history
        is not interpretations[-1].collapse_fingerprint_history
    )


def test_fixed_later_exception_keeps_interpretation_retention(workflow_env, retained_state):
    interpretation = _interpretation(1)
    workflow_env["interp"].return_value.run.return_value = interpretation

    def fail(_):
        state = retained_state[0]
        assert (
            state.current_collapse_fingerprint_history
            == interpretation.collapse_fingerprint_history
        )
        raise RuntimeError("synthetic tuner failure after interpretation")

    workflow_env["tune"].return_value.run.side_effect = fail
    with pytest.raises(RuntimeError, match="synthetic tuner failure"):
        _run(workflow_env, 1)
    state = retained_state[0]
    assert state.current_collapse_fingerprint_history == interpretation.collapse_fingerprint_history
    assert state.iteration_results == [] and not state.recent_tune_outputs
    assert state.previous_proposal_data is None
