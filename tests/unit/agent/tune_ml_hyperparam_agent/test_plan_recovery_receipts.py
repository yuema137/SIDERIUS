"""Malformed workload feedback must reach saved records and planner history."""

import pytest

from agent.prompts import PLANNER_FULL_WINDOW, get_planner_user_prompt
from tests.unit.agent.tune_ml_hyperparam_agent.test_condensed_resolution_history import (
    _later,
    _planner_history,
    _run_one_attempt,
)
from tests.unit.agent.tune_ml_hyperparam_agent.test_physical_rejection_capture import (
    agent_with_scripted_skill,
)

pytestmark = pytest.mark.usefixtures("synthetic_run_authorities")


@pytest.mark.parametrize("outcome", ["success", "skip", "error"])
def test_recovered_fraction_reaches_record_log_and_recent_and_condensed_history(
    tmp_path, agent_with_scripted_skill, outcome, capsys
):
    record = _run_one_attempt(
        tmp_path,
        agent_with_scripted_skill,
        outcome,
        {"eval_portion": 0.43},
        plan={"eval_portion": 0.002, "train_portion": 0.02},
    )
    event = next(e for e in record["resolution_events"] if e["field_path"] == "eval_portion")
    assert event["proposed"] == "0.002"
    # The single final round resolves evaluation to the default formal scope.
    assert event["executed"] == "1.0"
    assert event["authority"] == "schema_fallback:greater_than_equal"
    assert "eval_portion: proposed 0.002 -> effective 1.0" in capsys.readouterr().out
    for history in ([record], [record] + [_later(i) for i in range(PLANNER_FULL_WINDOW)]):
        rendered = _planner_history(get_planner_user_prompt(history))[0]
        assert event in rendered["resolution_events"]
