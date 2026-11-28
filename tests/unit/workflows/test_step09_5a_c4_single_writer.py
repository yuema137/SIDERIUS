"""Step 09.5a C4 — Amendment C: exactly ONE writable authority per carried value.

The operator's amendment names the failure this file exists to prevent:

```text
old local x mutates;
state.x also mutates;
synchronisation glue keeps them "in agreement."
```

That is duplicate authority with a keeper — A-1 reproduced inside the PR that
exists to remove it. Nothing behavioural would notice while the two agree, and
by the time they disagree the cause is a hundred lines away.

Defect only this file catches: a cross-iteration value acquiring a second
writer. Behavioural tests read the value's final state, which is identical
whether one writer or two produced it.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from core.chain_state import chain_state_field_names

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = REPO_ROOT / "src/workflows" / "model_exploration.py"
# The completed-body history policy `run_workflow` delegates to; it owns most
# carrier writes since the finite-loop extraction (PR #940).
HISTORY = REPO_ROOT / "src/workflows" / "research_history.py"
HISTORY_ENTRYPOINT = "advance_completed_history"
AUTHORED = REPO_ROOT / "src/tools/candidate_worker/loop_evidence.py"
PREFOLD_FIELDS = {"iteration_results", "current_collapse_fingerprint_history"}


def _function_ast(path: Path, name: str) -> ast.FunctionDef:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)


def _run_workflow_ast() -> ast.FunctionDef:
    return _function_ast(WORKFLOW, "run_workflow")


def _carrier_field(value, state_aliases, field_aliases):
    if isinstance(value, ast.Name):
        return field_aliases.get(value.id)
    if isinstance(value, ast.Subscript):
        return _carrier_field(value.value, state_aliases, field_aliases)
    if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name):
        if value.value.id in state_aliases:
            return value.attr
    return None


def _carrier_writes(fn: ast.FunctionDef) -> set[str]:
    """Bounded assignment/list-mutation census, including ordinary local aliases.

    This is not arbitrary Python dataflow, dynamic dispatch or reflection analysis.
    """
    carried = chain_state_field_names()
    out: set[str] = set()
    state_aliases = {"state"}
    field_aliases = {}
    for node in ast.walk(fn):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
            for target in targets:
                if isinstance(target, ast.Name):
                    if isinstance(node.value, ast.Name) and node.value.id in state_aliases:
                        state_aliases.add(target.id)
                    field = _carrier_field(node.value, state_aliases, field_aliases)
                    if field is not None:
                        field_aliases[target.id] = field
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        for t in targets:
            field = _carrier_field(t, state_aliases, field_aliases)
            if not isinstance(t, ast.Name) and field in carried:
                out.add(field)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"append", "extend", "insert", "clear", "pop", "remove"}:
                field = _carrier_field(node.func.value, state_aliases, field_aliases)
                if field in carried:
                    out.add(field)
    return out


def _prefold_writers(module, entrypoint):
    """Follow actual research_history imports called with this caller's state."""
    path = Path(module.__file__)
    imports = {
        item.asname or item.name
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.ImportFrom) and node.module == "workflows.research_history"
        for item in node.names
    }
    found = {}
    for node in ast.walk(_function_ast(path, entrypoint)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        if node.func.id not in imports or not node.args or not isinstance(node.args[0], ast.Name):
            continue
        if node.args[0].id != "state":
            continue
        actual = inspect.unwrap(getattr(module, node.func.id))
        definition = ast.parse(inspect.getsource(actual)).body[0]
        assert isinstance(definition, ast.FunctionDef)
        for field in _carrier_writes(definition) & PREFOLD_FIELDS:
            assert field not in found, f"repeated retention call for {field}"
            found[field] = actual
    return found


def _bare_local_writes(fn: ast.FunctionDef) -> dict[str, list[int]]:
    """Assignments to a BARE name that ``ChainState`` also declares.

    A bare `x = ...` alongside a live `state.x = ...` is the duplicate-writer
    shape. Attribute writes (`state.x = ...`) are the carrier's own and are not
    counted here.
    """
    carried = chain_state_field_names()
    out: dict[str, list[int]] = {}
    for node in ast.walk(fn):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        elif isinstance(node, (ast.For, ast.comprehension)):
            targets = [node.target]
        for t in targets:
            for name in ast.walk(t):
                if isinstance(name, ast.Name) and name.id in carried:
                    out.setdefault(name.id, []).append(getattr(node, "lineno", -1))
    return out


class TestSingleWriter:
    def test_prefold_writers_are_shared_reachable_and_source_bound(self, monkeypatch):
        """Both live callers reach the same writers, whose real source remains hashed."""
        from core import preflight_estimation
        from tools.candidate_worker import loop_evidence
        from workflows import model_exploration, research_history

        fixed = _prefold_writers(model_exploration, "run_workflow")
        authored = _prefold_writers(loop_evidence, "advance_body")
        assert set(fixed) == set(authored) == PREFOLD_FIELDS
        assert fixed == authored
        # Prior-history metric resolution must precede appending this body's stamp.
        calls = {
            getattr(loop_evidence, node.func.id, None): node.lineno
            for node in ast.walk(_function_ast(AUTHORED, "advance_body"))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        assert (
            calls[loop_evidence.history_metric]
            < calls[authored["iteration_results"]]
            < calls[authored["current_collapse_fingerprint_history"]]
            < calls[loop_evidence.advance_completed_history]
        )
        for path, entrypoint in ((WORKFLOW, "run_workflow"), (AUTHORED, "advance_body")):
            assert not (_carrier_writes(_function_ast(path, entrypoint)) & PREFOLD_FIELDS)
        assert not (_carrier_writes(_function_ast(HISTORY, HISTORY_ENTRYPOINT)) & PREFOLD_FIELDS)
        captured = {}
        fingerprint = preflight_estimation.source_fingerprint

        def capture(sources):
            captured.update(sources)
            return fingerprint(sources)

        monkeypatch.setattr(preflight_estimation, "source_fingerprint", capture)
        preflight_estimation.estimation_assembly_digest()
        root = Path(preflight_estimation.__file__).resolve().parents[1]
        for actual in fixed.values():
            source = inspect.getsourcefile(inspect.unwrap(actual))
            assert source is not None
            owner = Path(source).resolve()
            assert owner == Path(research_history.__file__).resolve()
            assert owner.relative_to(root).as_posix() in captured

    @pytest.mark.parametrize(
        "statement,field",
        [
            (
                "state.current_collapse_fingerprint_history = {}",
                "current_collapse_fingerprint_history",
            ),
            ("state.iteration_results.append(value)", "iteration_results"),
            ("items = state.iteration_results\n    items.append(value)", "iteration_results"),
            ("carrier = state\n    carrier.iteration_results.append(value)", "iteration_results"),
        ],
    )
    def test_prefold_detector_catches_direct_and_alias_mutation(self, statement, field):
        fn = ast.parse(f"def caller(state, value):\n    {statement}\n").body[0]
        assert isinstance(fn, ast.FunctionDef)
        assert _carrier_writes(fn) == {field}

    def test_no_carried_value_has_a_surviving_bare_local_writer(self):
        """Amendment C, at THIS milestone — not merely at the end of the PR."""
        offenders = _bare_local_writes(_run_workflow_ast())
        assert not offenders, (
            "these cross-iteration values are written both as a bare local and "
            f"through ChainState: {offenders}. Exactly one writable authority "
            "per carried value — synchronising two is the duplicate-authority "
            "shape this milestone removes."
        )

    def test_the_carrier_is_actually_written_in_the_loop(self):
        """Anti-vacuity: a workflow that stopped writing state entirely would
        satisfy the check above.

        Carrier writes live in `run_workflow` and in the history policy it
        calls; only writes inside those two function bodies count, so a write
        moved into a helper the loop never reaches does not keep this green.
        """
        run_workflow = _run_workflow_ast()
        calls = [
            n
            for n in ast.walk(run_workflow)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id == HISTORY_ENTRYPOINT
        ]
        assert len(calls) == 1, f"run_workflow must call {HISTORY_ENTRYPOINT} exactly once"
        written = _carrier_writes(run_workflow) | _carrier_writes(
            _function_ast(HISTORY, HISTORY_ENTRYPOINT)
        )
        assert len(written) >= 5, (
            f"only {sorted(written)} are written through the carrier — if the "
            "loop legitimately stopped mutating the rest, re-derive this floor"
        )

    @pytest.mark.parametrize("field", sorted(chain_state_field_names()))
    def test_every_carried_field_is_reachable_from_the_workflow(self, field):
        """A carrier field nothing reads is state with no consumer."""
        src = WORKFLOW.read_text(encoding="utf-8")
        assert f"state.{field}" in src, (
            f"ChainState declares {field} but run_workflow never touches it"
        )

    def test_the_detector_catches_a_planted_second_writer(self):
        """The guard must bite. Planting a bare local write for a carried value
        into a copy of the function must be detected."""
        carried = sorted(chain_state_field_names())[0]
        planted = ast.parse(
            f"def run_workflow():\n"
            f"    state = None\n"
            f"    {carried} = []\n"
            f"    state.{carried} = {carried}\n"
        )
        fn = next(n for n in ast.walk(planted) if isinstance(n, ast.FunctionDef))
        assert _bare_local_writes(fn) == {carried: [3]}
