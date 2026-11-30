"""Readiness closures must advance without waiting on an unrelated running unit (#1399)."""

import json
from pathlib import Path

import pytest

from tests.helpers.candidate_fanout import FALLBACK_ROUTE, selection_request
from tools.candidate_worker import launch_candidate, parallel_dispatch
from tools.candidate_worker.graph import GraphBody
from tools.candidate_worker.graph_evidence import verify_graph_trace
from tools.candidate_worker.models import CandidateRunReceipt
from tools.candidate_worker.parallel_models import (
    CapabilityResources,
    ParallelDispatch,
    UnitReceipt,
)
from tools.workflow_preview import WorkflowPreviewRequest, preview_workflow

from .test_native import native_runner as native_runner
from .test_parallel_dispatch import _budget, _FakeUnit
from .test_training import training_runner as training_runner


def _request(prepared, units):
    request = selection_request(
        prepared,
        branches=4,
        node_order=(
            "propose",
            "build0",
            "check0",
            "build3",
            "check3",
            "build1",
            "check1",
            "build2",
            "check2",
            "train",
        ),
    )
    raw = request.preview.model_dump(mode="json")
    raw["document"]["definition"]["routes"] = [FALLBACK_ROUTE]
    raw["execution_profile"] = "native-routed-candidate/v1"
    preview = WorkflowPreviewRequest.model_validate_json(json.dumps(raw))
    observed = preview_workflow(preview)
    cpu = CapabilityResources(gpu=False, host_memory_gib=1.0, cpu_slots=1)
    parallel = ParallelDispatch(
        capabilities={key: cpu for key in ("proposal", "implementation", "validation")},
        budget=_budget(units=units),
    )
    return request.model_copy(
        update={
            "preview": preview,
            "files": observed.files,
            "declaration_digest": preview.document.definition.declaration_digest(),
            "selected_constructor_routes": observed.selected_constructor_routes,
            "parallel": parallel,
        }
    )


class _GatedUnit(_FakeUnit):
    def __init__(self, path, active, *, released):
        super().__init__(path, 0, 0, active)
        self.released = released

    def poll(self):
        return super().poll() if self.released else None


class _Barrier:
    """Real unit children; explicit release gates decide observed process exits."""

    def __init__(self, monkeypatch, *, units, fail_during_closure=False):
        self.units = units
        self.fail_during_closure = fail_during_closure
        self.active = []
        self.processes = {}
        self.started = []
        self.closures = []
        self.last_blocked = None
        self.failed_at_closure = False
        self.overlapped = False
        original = GraphBody.next_node

        def next_node(body, running=frozenset()):
            state = (frozenset(body.evidence), running)
            assert state != self.last_blocked, "no-progress readiness spun without waiting"
            if self.failed_at_closure:
                assert "build3" in body.evidence and body.evidence["build3"].state == "failed", (
                    "failure not collected first"
                )
            before = frozenset(body.evidence)
            result = original(body, running)
            added = frozenset(body.evidence) - before
            if result is None and added:
                self.closures.extend(added)
                if fail_during_closure and "build1" in added:
                    process = self.processes["build3"]
                    process._code = 1
                    process.released = True
                    self.failed_at_closure = True
            self.last_blocked = state if result is None and not added else None
            return result

        monkeypatch.setattr(GraphBody, "next_node", next_node)
        monkeypatch.setattr(parallel_dispatch, "start_unit", self.start)
        monkeypatch.setattr(parallel_dispatch, "_wait_any", self.wait)

    def start(self, path, env):
        from tools.candidate_worker.unit_child import run_invocation_file

        node = path.parent.name
        self.started.append(node)
        self.active.append(node)
        if node == "build2":
            self.overlapped = "build3" in self.active
        run_invocation_file(path)
        # Completion is gated by named scheduler events, never poll counts.
        process = _GatedUnit(path, self.active, released=node not in ("check0", "build3"))
        self.processes[node] = process
        return process

    def wait(self, running):
        self.last_blocked = None
        if "check0" in running:
            if self.units == 2:
                assert "build3" in running
            node = "check0"
        elif "build3" in running:
            if self.units == 2 and not self.fail_during_closure:
                assert "build2" in self.started, "waited after closure before independent dispatch"
            node = "build3"
        else:
            raise AssertionError(f"unexpected wait: {tuple(running)}")
        process = self.processes[node]
        process.released = True
        assert process.poll() is not None
        return node


def _verify(request, receipt):
    assert receipt.graph_trace is not None, receipt.error
    launched = CandidateRunReceipt.model_validate_json(
        (Path(receipt.workspace) / "candidate_run/launch.json").read_bytes()
    )
    verify_graph_trace(request, launched, receipt)
    return {
        path.parent.name: UnitReceipt.model_validate_json(path.read_bytes())
        for path in (Path(receipt.workspace) / "candidate_run/units").glob("*/placement.json")
    }


@pytest.mark.parametrize("units", [1, 2])
def test_closures_reach_independent_work_before_waiting(
    prepared, training_runner, monkeypatch, units
):
    """Two real route closures precede build2; the old waiter loses its overlap.

    The capacity-one control executes this same admitted graph before the repair
    and proves that progress never bypasses placement. No-progress reads must wait.
    """
    request = _request(prepared, units)
    barrier = _Barrier(monkeypatch, units=units)
    receipt = launch_candidate(request)
    assert receipt.status == "completed", receipt.error
    records = _verify(request, receipt)
    assert barrier.closures == ["build1", "check1"]
    assert barrier.overlapped == (units == 2)
    assert {"build1", "check1"}.isdisjoint(records)
    entries = {item.node_id: item for item in receipt.graph_trace.nodes}
    for node in ("build1", "check1"):
        assert (entries[node].state, entries[node].reason) == ("skipped", "route_not_selected")
    assert (records["build2"].started_event < records["build3"].ended_event) == (units == 2)
    assert records["build2"].ended_event < records["check2"].started_event


def test_failure_exiting_during_closure_is_collected_before_next_readiness(
    prepared, training_runner, monkeypatch
):
    """The outer collect-first loop must run between closures, before dispatching build2."""
    request = _request(prepared, 2)
    barrier = _Barrier(monkeypatch, units=2, fail_during_closure=True)
    receipt = launch_candidate(request)
    assert receipt.status == "failed", receipt.error
    records = _verify(request, receipt)
    assert barrier.failed_at_closure
    assert "build2" not in barrier.started
    assert records["build3"].exit == "process_failed"
    entries = {item.node_id: item for item in receipt.graph_trace.nodes}
    assert entries["build1"].state == "skipped"
    assert entries["build2"].state == "blocked"
