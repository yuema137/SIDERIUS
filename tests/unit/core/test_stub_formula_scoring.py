"""Issue 1423: pseudo scoring must satisfy the parent's formula evidence check.

The parent re-derives every term from the transported raw values
(``validate_child_evaluation``). A stub that omits ``evaluation_result``, or
draws source values outside a ``refuse`` term's bounds, fails that check the
same way the Pet weighted-selection pseudo run did. The masked pack's formula
references its primary (``masked_mse``, refuse in [0, 1]) and its secondary
(``masked_mae``, refuse in [0, 10]); the legacy synthetic band [-3, -2] is
outside both intervals, so in-bounds drawing is load-bearing.
"""

import random
from pathlib import Path

import pytest

from core.stub_sandbox import StubSandbox
from execute_tools.evaluation_child import EvaluationNotScoreableError, validate_child_evaluation
from tests.helpers.tuner_composed_fixture import _isolated_registrations
from tests.unit.nodes.test_formula_selection_tuner_wiring import FORMULA, _masked_manifest
from workflows.task_composition import bind_run_task_composition, compose_run_task_bindings

ARGS = ("attempt", "run", "synthetic_model", {}, {}, {})


def _score(tmp_path: Path, evaluation, name: str) -> dict:
    with _isolated_registrations():
        composition = compose_run_task_bindings(str(_masked_manifest(tmp_path / name, evaluation)))
        with bind_run_task_composition(composition, physical_data_root=str(tmp_path)):
            sandbox = StubSandbox(workspace=str(tmp_path / f"{name}_ws"), run_id="stream")
            outcome = sandbox.execute_scoring(*ARGS)
    return {"outcome": outcome, "composition": composition}


def test_formula_scoring_passes_the_parent_evidence_check(tmp_path):
    scored = _score(tmp_path, FORMULA, "formula")
    outcome, composition = scored["outcome"], scored["composition"]
    assert outcome["status"] == "success"
    results = outcome["results"]
    evidence = validate_child_evaluation(results, composition)
    assert evidence is not None and evidence.aggregate == results["denoising_score"]
    assert [c.component_id for c in evidence.components] == ["mse", "mae"]
    assert not any(c.clipped for c in evidence.components)


def test_plain_composition_keeps_the_legacy_payload_and_stream(tmp_path):
    """Without formula terms the stub must not consume extra draws or add keys.

    The expectation follows the documented ``random.Random(run_id)`` stream:
    each legacy scoring call draws one scalar and nine vector values, so an
    extra draw shifts the second call's scalar.
    """
    stream = random.Random("stream")
    expected = []
    for _ in range(2):
        scalar = stream.uniform(-3.0, -2.0)
        expected.append((scalar, [stream.uniform(-3.0, -2.0) for _ in range(9)]))
    with _isolated_registrations():
        composition = compose_run_task_bindings(str(_masked_manifest(tmp_path / "plain", None)))
        with bind_run_task_composition(composition, physical_data_root=str(tmp_path)):
            sandbox = StubSandbox(workspace=str(tmp_path / "plain_ws"), run_id="stream")
            calls = [sandbox.execute_scoring(*ARGS)["results"] for _ in range(2)]
    assert [(r["denoising_score"], r["file_vector"]) for r in calls] == expected
    assert not any("evaluation_result" in r for r in calls)


def test_refused_formula_evidence_reaches_the_parent_as_a_typed_refusal(tmp_path, monkeypatch):
    """Without declared bounds the legacy band violates ``refuse`` terms.

    The stub must then return the child's refusal envelope (status ``error``
    with component evidence), which the parent raises as a typed refusal
    instead of a transport error or a silent success.
    """
    import core.pseudo_scoring as pseudo_scoring

    monkeypatch.setattr(pseudo_scoring, "_term_bounds", lambda composition: {})
    scored = _score(tmp_path, FORMULA, "refused")
    outcome = scored["outcome"]
    assert outcome["status"] == "error"
    assert outcome["results"]["denoising_score"] is None
    with pytest.raises(EvaluationNotScoreableError):
        validate_child_evaluation(outcome["results"], scored["composition"])


def test_constraint_only_evaluation_passes_the_parent_check_and_keeps_source(tmp_path):
    """#1295: a primary-selection task with constraints must transport constraint evidence.

    Without it the parent, which binds a selection for constraints, rejects every
    pseudo round as a transport error. ``masked_mae <= 0`` holds on the legacy band.
    """
    constrained = {
        "components": FORMULA["components"],
        "selection": {"kind": "primary"},
        "constraints": [{"component": "mae", "op": "<=", "threshold": 0.0}],
    }
    scored = _score(tmp_path, constrained, "constrained")
    outcome, composition = scored["outcome"], scored["composition"]
    assert outcome["status"] == "success"
    results = outcome["results"]
    evidence = validate_child_evaluation(results, composition)
    assert evidence is not None and evidence.aggregate == results["denoising_score"]
    assert [c.satisfied for c in evidence.constraints] == [True]
    assert results["metric_result"]["metric_id"] == "masked_mse"


@pytest.mark.parametrize("evaluation", [None, FORMULA], ids=["absent", "formula"])
def test_scoring_uses_one_canonical_snapshot(tmp_path, monkeypatch, evaluation):
    """Pseudo shares the child owner; absence never constructs a metric."""
    import workflows.task_composition as owner

    with _isolated_registrations():
        manifest = _masked_manifest(tmp_path / "snapshot", evaluation)
        composition = compose_run_task_bindings(str(manifest))
        reads = []
        canonical_read = owner._read_manifest
        path_read = Path.read_text

        def read_canonical(path):
            reads.append("canonical")
            return canonical_read(path)

        def read_path(path, *args, **kwargs):
            if path == manifest:
                reads.append("private")
            return path_read(path, *args, **kwargs)

        def unexpected_metric(*args, **kwargs):
            pytest.fail("absent evaluation must not reconstruct the primary metric")

        monkeypatch.setattr(owner, "_read_manifest", read_canonical)
        monkeypatch.setattr(Path, "read_text", read_path)
        if evaluation is None:
            monkeypatch.setattr(owner, "_compose_metric", unexpected_metric)
        with bind_run_task_composition(composition, physical_data_root=str(tmp_path)):
            sandbox = StubSandbox(workspace=str(tmp_path / "snapshot_ws"), run_id="stream")
            for _ in range(2):
                assert sandbox.execute_scoring(*ARGS)["status"] == "success"
        assert reads == ["canonical", "canonical"]


@pytest.mark.parametrize("invalid", [None, []], ids=["explicit-null", "nonmapping"])
def test_changed_invalid_declaration_has_the_child_and_parent_refusal(tmp_path, invalid):
    """A bound manifest changed after admission cannot bypass canonical validation."""
    import yaml

    from workflows.task_composition import TaskCompositionError, compose_scoring_child_bindings

    with _isolated_registrations():
        manifest = _masked_manifest(tmp_path / "invalid", FORMULA)
        composition = compose_run_task_bindings(str(manifest))
        raw = yaml.safe_load(manifest.read_text())
        raw["evaluation"] = invalid
        manifest.write_text(yaml.safe_dump(raw))
        messages = []
        for compose in (compose_run_task_bindings, compose_scoring_child_bindings):
            with pytest.raises(
                TaskCompositionError, match="evaluation must be a mapping"
            ) as caught:
                compose(str(manifest))
            messages.append(str(caught.value))
        with bind_run_task_composition(composition, physical_data_root=str(tmp_path)):
            sandbox = StubSandbox(workspace=str(tmp_path / "invalid_ws"), run_id="stream")
            with pytest.raises(
                TaskCompositionError, match="evaluation must be a mapping"
            ) as caught:
                sandbox.execute_scoring(*ARGS)
        assert messages == [str(caught.value)] * 2


def test_unbound_scoring_never_reads_a_manifest(tmp_path, monkeypatch):
    import workflows.task_composition as owner
    from execute_tools.data_paths import bind_physical_data_root

    def unexpected_read(*args, **kwargs):
        pytest.fail("unbound pseudo scoring must not read a manifest")

    monkeypatch.setattr(owner, "_read_manifest", unexpected_read)
    with bind_physical_data_root(str(tmp_path)):
        sandbox = StubSandbox(workspace=str(tmp_path / "unbound_ws"), run_id="stream")
        stream = random.Random("stream")
        for _ in range(2):
            expected = {
                "denoising_score": stream.uniform(-3.0, -2.0),
                "file_vector": [stream.uniform(-3.0, -2.0) for _ in range(9)],
                "is_degenerate": False,
                "failure_reason": None,
            }
            assert sandbox.execute_scoring(*ARGS) == {"status": "success", "results": expected}
