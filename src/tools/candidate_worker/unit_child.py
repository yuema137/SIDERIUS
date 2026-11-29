"""Known unit child: execute one graph node invocation in its own process (B3-3).

The parent worker already bound the generated library to the workspace; the
binding is inherited through the environment and checked here before any
native task consumer is imported. Process-global registries and the torch
default RNG therefore start fresh for every unit.
"""

import os
import sys
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from core.generated_library import generated_library_is_workspace_bound, verified_chain_workspace

#: `-m` would otherwise put the unit's cwd (the writable workspace, where an
#: earlier unit's generated code can write) first on `sys.path`.
SAFE_PATH_ENV = "PYTHONSAFEPATH"
#: Set by the runner when it added the safe-path flag; the child then drops the
#: flag so its own subprocesses see the worker's environment unchanged.
SAFE_PATH_ADDED_ENV = "SIDERIUS_UNIT_SAFE_PATH_ADDED"

if TYPE_CHECKING:
    from core.execution_deadline import ExecutionDeadline
    from workflows.task_composition import RunTaskComposition

    from .budget import WorkerBudget
    from .unit_models import NodeInvocation, NodeOutput, NodeUnitResult


def execute_unit(
    invocation: "NodeInvocation",
    composition: "RunTaskComposition",
    budget: "WorkerBudget | None" = None,
) -> "tuple[NodeOutput, Path]":
    """The native phase call `graph.execute_fanout` made in-process before B3-3.

    Native modules are imported here, after the entry checked the inherited
    generated-library binding (import order is an execution invariant).
    ``budget`` is the unit's re-anchored worker budget (issues #984, #1548); the
    validation phase also bounds its pytest child with it.
    """
    from .invocation import invocation_from_storage
    from .layout import tuning_input_path
    from .unit_models import (
        ImplementationUnit,
        InterpretationUnit,
        LiteratureUnit,
        ProposalUnit,
        TuningUnit,
        ValidationUnit,
    )

    request, initial, config, unit = (
        invocation.request,
        invocation.initial,
        invocation.config,
        invocation.unit,
    )
    context = invocation_from_storage(
        initial,
        node_id=invocation.node_id,
        phase=unit.phase,
        storage=invocation.storage,
        iteration=invocation.iteration,
    )
    if isinstance(unit, TuningUnit):
        from .training import run_training

        context.require_resolved_binding(
            initial,
            run_name=request.run_name,
            node_id=invocation.node_id,
            phase="tuning",
            storage=invocation.storage,
            implementation_directory="",
        )
        return run_training(
            context,
            unit.proposal,
            unit.implementation,
            unit.validation,
            unit.admission.restore(composition, config),
            storage=invocation.storage,
            chain_formal_incumbent_reference=unit.chain_formal_incumbent_reference,
            input_path=tuning_input_path(
                Path(initial.workspace), invocation.node_id, iteration=invocation.iteration
            ),
        )
    if isinstance(unit, InterpretationUnit):
        from .interpretation import run_interpretation

        return run_interpretation(context, initial, unit.inputs, config)
    if isinstance(unit, LiteratureUnit):
        from .literature_phase import run_literature

        return run_literature(context, request, initial, unit.inputs)
    from . import phases

    if isinstance(unit, ProposalUnit):
        return phases.run_proposal(context, request, initial, unit.inputs, config)
    if isinstance(unit, ImplementationUnit):
        return phases.run_implementation(
            context,
            request,
            initial,
            unit.inputs,
            config,
            unit.proposal,
            composition.implementor_blocks,
        )
    assert isinstance(unit, ValidationUnit)
    return phases.run_validation(
        context,
        request,
        initial,
        unit.inputs,
        config,
        unit.proposal,
        unit.implementation,
        budget=budget,
    )


def _unit_budget(invocation: "NodeInvocation") -> "WorkerBudget | None":
    """Re-anchor the dispatching worker's remaining budget in this process (#984, #1548).

    Anchored right after the invocation is read, so spawn and decode time are
    not charged: like the worker's own anchor, the value is an upper bound and
    the outer sandbox limit still governs. ``None`` when the worker had no budget.
    """
    from .budget import WorkerBudget

    seconds = invocation.worker_budget_seconds
    return None if seconds is None else WorkerBudget.start(seconds)


def _raised_failure(
    error: BaseException, deadline: "ExecutionDeadline | None"
) -> Literal["prompt_profile_integrity", "deadline_exceeded"] | None:
    """The classified cause of a raising unit: a prompt-profile integrity stop
    (#1542), a stop by the worker budget bound in this unit (#1590), or None."""
    from agent.prompt_rendering import prompt_profile_failure
    from core.execution_deadline import stopped_by

    if prompt_profile_failure(error) is not None:
        return "prompt_profile_integrity"
    if deadline is not None and stopped_by(error, deadline):
        return "deadline_exceeded"
    return None


def _result_payload(result: "NodeUnitResult") -> bytes:
    """Retain cleanup evidence when a returned output exceeds its outer envelope."""
    from core.control_json import ControlOverflow

    from .unit_models import NodeUnitResult
    from .unit_transport import encode_transport

    try:
        return encode_transport(result)
    except ControlOverflow:
        if result.outcome != "returned":
            raise
    failed = NodeUnitResult(
        node_id=result.node_id,
        phase=result.phase,
        outcome="raised",
        lifecycles=result.lifecycles,
    )
    print("Unit returned output exceeds the result transport envelope.", file=sys.stderr)
    # Never truncate lifecycle evidence: an oversized failure still fails closed.
    return encode_transport(failed)


def run_invocation_file(path: Path) -> None:
    """Execute the invocation at `path` and publish its write-once result beside it."""
    from contextlib import nullcontext

    from agent.token_unit import bind_token_unit
    from core.durable_io import publish_bytes_write_once
    from core.runtime_control.observed_subprocess import ProcessLifecycle, observe_process_lifecycle
    from workflows.task_composition import bind_run_task_composition, compose_run_task_bindings

    from .graph_evidence import read_graph_control
    from .unit_models import NodeInvocation, NodeUnitResult
    from .unit_transport import decode_transport, encode_transport

    invocation = decode_transport(NodeInvocation, read_graph_control(path))
    budget = _unit_budget(invocation)
    if os.path.abspath(verified_chain_workspace()) != os.path.abspath(invocation.initial.workspace):
        raise ValueError("unit child workspace binding disagrees with its invocation")

    def finished(**values: Any) -> NodeUnitResult:
        return NodeUnitResult(node_id=invocation.node_id, phase=invocation.unit.phase, **values)

    lifecycles: list[ProcessLifecycle] = []
    deadline: ExecutionDeadline | None = None
    with observe_process_lifecycle(lifecycles.append):
        try:
            composition = compose_run_task_bindings(invocation.manifest_path)
            if composition.semantic_fingerprint != invocation.composition_fingerprint:
                raise ValueError("unit child composition disagrees with the dispatching body")
            with (
                bind_run_task_composition(
                    composition, physical_data_root=invocation.physical_data_root
                ),
                bind_token_unit(invocation.node_id) if invocation.parallel else nullcontext(),
                # The worker's remaining wall budget, seen by LLMBridge (#1548).
                budget.deadline_scope() if budget is not None else nullcontext() as deadline,
            ):
                output, record = execute_unit(invocation, composition, budget)
            result = finished(
                outcome="returned",
                output=encode_transport(output).decode(),
                record_path=str(record),
            )
        except Exception as error:
            traceback.print_exc()
            result = finished(outcome="raised", failure=_raised_failure(error, deadline))
        except SystemExit as error:
            code = error.code
            result = finished(
                outcome="exited",
                exit_code=code if code is None or isinstance(code, (int, str)) else str(code),
            )
        except KeyboardInterrupt:
            result = finished(outcome="interrupted")
    result = result.model_copy(update={"lifecycles": tuple(lifecycles)})
    publish_bytes_write_once(str(path.with_name("result.json")), _result_payload(result))


if __name__ == "__main__":
    # One worker log: stderr joins the inherited stdout (the worker's log file),
    # because the process supervisor pipes stderr.
    os.dup2(1, 2)
    if os.environ.pop(SAFE_PATH_ADDED_ENV, None) is not None:
        os.environ.pop(SAFE_PATH_ENV, None)  # this interpreter already started safe
    if not generated_library_is_workspace_bound():
        raise SystemExit("unit child requires the worker's workspace generated-library binding")
    run_invocation_file(Path(sys.argv[1]))
