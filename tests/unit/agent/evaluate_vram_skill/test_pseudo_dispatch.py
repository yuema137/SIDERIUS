"""The tuner must select synthetic admission from the actual sandbox type."""

import importlib
from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from agent.llm_bridge import StubLLMBridge
from core.sandbox_executor import TidmadSandbox
from core.stub_sandbox import StubSandbox
from execute_tools.data_paths import bind_physical_data_root
from execute_tools.task_data_path import bind_task_data_path
from nodes.ml_hyperparameter_tune_agent.contracts import (
    AttemptIdentity,
    AttemptOrdering,
    AttemptStage,
)
from nodes.ml_hyperparameter_tune_agent.planning import prepare_attempt
from tests.unit.nodes.ml_hyperparameter_tune_agent.test_c12p_b11_composed_seg_size_authoring import (
    _bindings,
    _composed_input,
    _ScopeRecorder,
)

execution = importlib.import_module("nodes.ml_hyperparameter_tune_agent.execution")


@pytest.mark.parametrize("pseudo", [True, False])
def test_tuner_dispatches_only_stub_sandbox(tmp_path, monkeypatch, pseudo):
    """Forcing pseudo_training=False loses the stub witness; True loses the real one."""
    with bind_physical_data_root(str(tmp_path)):
        sandbox = StubSandbox(workspace=str(tmp_path)) if pseudo else MagicMock()
    bindings = MagicMock(sandbox=sandbox)
    prepared = MagicMock()
    monkeypatch.setattr(execution, "_check_and_record_guardrail_skip", lambda **kw: False)
    monkeypatch.setattr(execution, "build_attempt_task_probe_data", lambda **kw: None)
    seen = []

    class ReachedAdapter(Exception):
        pass

    def capture(**kwargs):
        seen.append(kwargs["pseudo_training"])
        raise ReachedAdapter

    monkeypatch.setattr(execution, "run_production_preflight", capture)
    with pytest.raises(ReachedAdapter):
        execution.run_admission_preflight(
            bindings,
            prepared,
            MagicMock(),
            MagicMock(),
            formal_trial_winner=None,
            physical_rejections_buffer=[],
        )
    assert seen == [pseudo]


def test_pseudo_llm_with_real_sandbox_keeps_physical_admission(tmp_path, monkeypatch):
    """Treating a stub LLM provider as synthetic training must fail this witness.

    The existing recording planner authors the validated fixture plan. The
    actual stub bridge is paired with the real sandbox only for admission;
    this does not exercise stub planning or full tuner startup.
    """
    source = _ScopeRecorder()
    bindings = _bindings(_composed_input(), tmp_path, source)
    identity = AttemptIdentity(round_index=1, attempt_in_round=1, is_formal_round=False)
    with bind_task_data_path(source):
        prepared = prepare_attempt(
            bindings,
            attempt_ordering=AttemptOrdering(),
            identity=identity,
            total_attempts=1,
            attempts_this_round=1,
            formal_trial_winner=None,
        )
    with bind_physical_data_root(str(tmp_path)):
        sandbox = TidmadSandbox(
            metadata_source="local", run_name="pseudo_llm", workspace=str(tmp_path)
        )
    bindings = replace(bindings, sandbox=sandbox, brain=StubLLMBridge())
    monkeypatch.setattr(execution, "_check_and_record_guardrail_skip", lambda **kw: False)
    monkeypatch.setattr(execution, "build_attempt_task_probe_data", lambda **kw: None)
    seen = []

    class ReachedAdapter(Exception):
        pass

    def capture(**kwargs):
        seen.append((kwargs["pseudo_training"], kwargs["plugin_dir"], kwargs["loss_dir"]))
        # Stop before the external adapter can measure resources or launch workers.
        raise ReachedAdapter

    monkeypatch.setattr(execution, "run_production_preflight", capture)
    with pytest.raises(ReachedAdapter):
        execution.run_admission_preflight(
            bindings,
            prepared,
            identity,
            AttemptStage("guardrails"),
            formal_trial_winner=None,
            physical_rejections_buffer=[],
        )
    assert seen == [(False, sandbox.plugin_dir, sandbox.loss_dir)]
