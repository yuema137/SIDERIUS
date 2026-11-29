"""Paper-shaped fixed-workflow argv survives ``run_chain.sh`` end to end.

Defect (v1.1.0 freeze, 2026-11-02): siderius-exp's fixed paper workflows
(LIGO, Project 8 dual representation, TESS, TIDMAD main) render
``--no-disclose_execution_constraints``,
``--runtime_verification_pathological_min_unit_ms 0`` and (TIDMAD main)
``--is_trial`` into a ``run_chain.sh`` launch. ``run_one_iteration.py``
accepts all three, but the chain parser rejected them with ``Unknown arg``
before any iteration started.

The fixtures below mirror the flag shapes of those workflows (values from
siderius-exp e174ed786 ``experiments/*/main_fixed_workflow*/workflow.json``
plus the information-treatment and launcher-owned arguments). They are
generic launcher inputs; no task semantics are read here.

Issue1512 adds a generic BooleanOptionalAction companion: both polarities,
explicit token preservation and one omitted/default posture. Current shell
forwarding is correct; these are regression witnesses for default-masked loss.
The scalar companion covers five operational ceilings with nondefault,
explicit-default and omitted inputs, retaining their typed values and tokens.

The check is semantic, not textual: the child argv printed by ``--dry-run``
is parsed by the runner's own ``build_parser`` and, for every runner flag the
chain received, the parsed destination must equal what the runner would have
parsed from that flag directly. A changed typed value fails. The Boolean
companion also checks explicit-token presence where the shell contract
requires it, catching default-valued inputs a value-only check can miss.
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
from pathlib import Path

import pytest

from workflows.standard_cli import build_parser

REPO_ROOT = Path(__file__).resolve().parents[3]
RUN_CHAIN = REPO_ROOT / "scripts" / "launch" / "run_chain.sh"
RUNNER_NAME = "run_one_iteration.py"

_TREATMENT = (
    "--experiment_arm",
    "fixture-no-prior",
    "--no-data_analysis_enabled",
    "--ml_lit_review_enabled",
)
_SHARED = (
    "--no-runtime_watchdog",
    "--max_rounds",
    "2",
    "--plan_overrides",
    '{"is_trial": true}',
    "--max_epochs",
    "100",
    "--trial_max_epochs",
    "100",
    "--formal_max_epochs",
    "100",
    "--formal_eval_portion",
    "1.0",
    "--training_validation_portion",
    "0.1",
    "--training_budget_reserve_fraction",
    "0.2",
    "--no-disclose_execution_constraints",
    "--gpu_admission_enforcement",
    "observe_only",
    "--runtime_verification_pathological_min_unit_ms",
    "0",
    "--run_seed",
    "20260922",
    "--workflow_parameter_rules",
    '{"rules":{"train_config.lr_schedule":{"exact":null}}}',
)
PAPER_POSTURES = {
    "ligo_agent_scope": (
        "--trial_time_budget_minutes",
        "10",
        "--formal_time_budget_minutes",
        "30",
        "--trial_vram_budget_gb",
        "16",
        "--formal_vram_budget_gb",
        "16",
        "--formal_training_scope_source",
        "agent",
    ),
    "project8_dual_operator_scope": (
        "--trial_time_budget_minutes",
        "30",
        "--formal_time_budget_minutes",
        "120",
        "--trial_vram_budget_gb",
        "40",
        "--formal_vram_budget_gb",
        "40",
        "--formal_training_scope_source",
        "operator",
        "--formal_portion",
        "1.0",
        "--formal_train_portion",
        "1.0",
    ),
    "tidmad_main_explicit_is_trial": (
        "--trial_time_budget_minutes",
        "30",
        "--formal_time_budget_minutes",
        "120",
        "--trial_vram_budget_gb",
        "40",
        "--formal_vram_budget_gb",
        "40",
        "--formal_training_scope_source",
        "operator",
        "--formal_portion",
        "0.1",
        "--formal_train_portion",
        "1.0",
        "--is_trial",
    ),
}


def _runner_flags(argv: list[str]) -> list[str]:
    """Runner-recognised flags (with their values) from a chain argv."""
    actions = {s: a for a in build_parser()._actions for s in a.option_strings}
    kept: list[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        action = actions.get(token)
        width = 0 if action is None or action.nargs == 0 else 1
        if action is not None:
            kept.extend(argv[index : index + 1 + width])
        index += 1 + width
    return kept


def _child_argv(stdout: str) -> list[str]:
    marker = "[DRY-RUN] would exec from"
    assert stdout.count(marker) == 1, stdout
    command = shlex.split(stdout.split(marker, 1)[1].splitlines()[1])
    runner = next(i for i, token in enumerate(command) if token.endswith(RUNNER_NAME))
    return command[runner + 1 :]


def _dry_run_child(chain_argv: list[str], workspace: Path) -> list[str]:
    proc = subprocess.run(
        ["bash", str(RUN_CHAIN), *chain_argv],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert not workspace.exists()
    return _child_argv(proc.stdout)


@pytest.mark.parametrize("posture", sorted(PAPER_POSTURES))
def test_paper_workflow_flags_reach_the_iteration_with_their_meaning(
    tmp_path: Path, posture: str
) -> None:
    workspace = tmp_path / "workspace"
    chain_argv = [
        "--mode",
        "lilab",
        "--workspace",
        str(workspace),
        "--data_dir",
        str(tmp_path),
        "--run_name",
        "paper-shape",
        "--result_authority",
        "scientific",
        "--ml_lit_review_config",
        str(tmp_path / "literature_review.yaml"),
        *_TREATMENT,
        "--task_composition",
        str(REPO_ROOT / "configs" / "task_composition" / "quickstart.yaml"),
        "--num_iterations",
        "1",
        *_SHARED,
        *PAPER_POSTURES[posture],
        "--dry-run",
    ]
    child_argv = _dry_run_child(chain_argv, workspace)
    parser = build_parser()
    child = parser.parse_args(child_argv)
    requested = _runner_flags(chain_argv)
    direct = parser.parse_args(requested)
    actions = {s: a for a in parser._actions for s in a.option_strings}
    received = [t for t in requested if t in actions]
    assert {
        "--no-disclose_execution_constraints",
        "--runtime_verification_pathological_min_unit_ms",
    } <= set(received)
    for flag in received:
        dest = actions[flag].dest
        assert getattr(child, dest) == getattr(direct, dest), (
            f"{flag}: chain delivered {getattr(child, dest)!r}, "
            f"runner expects {getattr(direct, dest)!r}"
        )


# These two documented shell encodings forward False only; explicit default
# True intentionally remains omitted. Other BooleanOptionalAction inputs are
# pass-throughs that retain an explicit spelling even when it equals default.
_DEFAULT_TRUE_OMITTED = frozenset({"force_formal_round", "health_gate_enabled"})


def _boolean_actions() -> list[argparse.BooleanOptionalAction]:
    actions = [
        action
        for action in build_parser()._actions
        if isinstance(action, argparse.BooleanOptionalAction)
    ]
    assert actions, "the Boolean forwarding witness must not become vacuous"
    return actions


def _minimal_chain_argv(tmp_path: Path, flags: list[str]) -> tuple[list[str], Path]:
    workspace = tmp_path / "workspace"
    return [
        "--mode",
        "lilab",
        "--workspace",
        str(workspace),
        "--data_dir",
        str(tmp_path),
        "--run_name",
        "boolean-forwarding",
        "--task_composition",
        str(REPO_ROOT / "configs" / "task_composition" / "quickstart.yaml"),
        "--num_iterations",
        "1",
        # Match the existing dry-run ingress: a path is transported, not read.
        "--ml_lit_review_config",
        str(tmp_path / "literature_review.yaml"),
        *flags,
        "--dry-run",
    ], workspace


@pytest.mark.parametrize("enabled", [True, False], ids=["true", "false"])
@pytest.mark.parametrize("action", _boolean_actions(), ids=lambda action: action.dest)
def test_boolean_polarity_reaches_the_child_command(
    tmp_path: Path, action: argparse.BooleanOptionalAction, enabled: bool
) -> None:
    """False must not collapse to True; explicit default values retain tokens."""
    positive, negative = action.option_strings
    assert not positive.startswith("--no-") and negative.startswith("--no-")
    supplied, opposite = (positive, negative) if enabled else (negative, positive)
    chain_argv, workspace = _minimal_chain_argv(tmp_path, [supplied])
    child_argv = _dry_run_child(chain_argv, workspace)
    parser = build_parser()
    child = parser.parse_args(child_argv)
    direct = parser.parse_args(_runner_flags(chain_argv))
    assert getattr(direct, action.dest) is enabled
    assert getattr(child, action.dest) is enabled, (
        f"{supplied}: child delivered {getattr(child, action.dest)!r}, expected {enabled!r}"
    )
    assert opposite not in child_argv
    if enabled and action.dest in _DEFAULT_TRUE_OMITTED:
        assert supplied not in child_argv
    else:
        assert child_argv.count(supplied) == 1, f"explicit {supplied} was lost or duplicated"


def test_omitted_booleans_preserve_runner_defaults(tmp_path: Path) -> None:
    """One omitted posture covers True and None defaults without forcing values."""
    chain_argv, workspace = _minimal_chain_argv(tmp_path, [])
    child_argv = _dry_run_child(chain_argv, workspace)
    parser = build_parser()
    child = parser.parse_args(child_argv)
    direct = parser.parse_args(_runner_flags(chain_argv))
    for action in _boolean_actions():
        assert not set(action.option_strings).intersection(child_argv)
        assert getattr(direct, action.dest) == action.default
        assert getattr(child, action.dest) == action.default


# Operational ceilings only: these legal inputs distinguish forwarding from
# parser defaults. They are not workload recommendations or task readiness.
_NUMERIC_CEILING_VALUES = {
    "validation_max_train_samples": 11,
    "validation_max_samples": 17,
    "vram_probe_step_timeout_seconds": 180.125,
    "vram_preflight_total_timeout_seconds": 900.375,
    "vram_preflight_host_memory_limit_gb": 2.25,
}
_NUMERIC_TIMEOUT_DEFAULTS = {
    "vram_probe_step_timeout_seconds": 180.0,
    "vram_preflight_total_timeout_seconds": 900.0,
}


def _numeric_ceiling_actions() -> list[argparse.Action]:
    actions = [
        action
        for action in build_parser()._actions
        if action.nargs is None
        and action.choices is None
        and (
            (action.type is int and action.dest.startswith("validation_max_"))
            or (action.type is float and action.dest.startswith(("vram_probe_", "vram_preflight_")))
        )
    ]
    assert {action.dest for action in actions} == set(_NUMERIC_CEILING_VALUES), (
        "new scalar ceilings need independently reviewed legal witness values"
    )
    return actions


@pytest.mark.parametrize("posture", ["nondefaults", "explicit_defaults", "omitted"])
def test_scalar_ceiling_values_and_presence_reach_child(tmp_path: Path, posture: str) -> None:
    """Typed values catch substitution; presence catches default-masked loss."""
    supplied = {
        "nondefaults": _NUMERIC_CEILING_VALUES,
        "explicit_defaults": _NUMERIC_TIMEOUT_DEFAULTS,
        "omitted": {},
    }[posture]
    flags = [token for dest, value in supplied.items() for token in (f"--{dest}", str(value))]
    chain_argv, workspace = _minimal_chain_argv(tmp_path, flags)
    child_argv = _dry_run_child(chain_argv, workspace)
    parser = build_parser()
    child = parser.parse_args(child_argv)
    direct = parser.parse_args(_runner_flags(chain_argv))
    for action in _numeric_ceiling_actions():
        dest = action.dest
        expected = supplied.get(dest, _NUMERIC_TIMEOUT_DEFAULTS.get(dest))
        # Literal fixture expectations are independent of parser/shell defaults.
        for parsed in (direct, child):
            actual = getattr(parsed, dest)
            assert type(actual) is type(expected), f"{dest}: wrong scalar type"
            assert actual == expected, f"{dest}: delivered {actual!r}, expected {expected!r}"
        flag = f"--{dest}"
        if expected is None:
            assert action.default is None
            assert flag not in child_argv
        else:
            assert child_argv.count(flag) == 1, f"{flag}: numeric input was lost or duplicated"
