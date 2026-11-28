"""Selected numeric/inventory planner-body functions stay identity-bound (#1627).

Roots come from actual planner callsites and runtime callables. Follow referenced
first-party function globals/nonlocals, unwrapping decorators, rather than all
imports of the proposal package. Classes, input-model properties, module-attribute
calls and arbitrary dynamic dispatch are outside this bounded function guard.
"""

from __future__ import annotations

import ast
import importlib
import inspect
from collections.abc import Callable, Mapping
from pathlib import Path
from textwrap import dedent

import pytest

from agent import llm_bridge, planner_strategy, prompts

AGENT_ROOT = Path(planner_strategy.__file__).resolve().parent
SRC_ROOT = AGENT_ROOT.parent


def _tree(function: Callable) -> ast.Module:
    return ast.parse(dedent(inspect.getsource(inspect.unwrap(function))))


def _assert_calls(function: Callable, name: str) -> None:
    assert any(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name
        for node in ast.walk(_tree(function))
    ), f"selected planner body call to {name} changed; review the guard root"


def _body_roots() -> tuple[Callable, Callable]:
    _assert_calls(prompts.get_planner_user_prompt, "_format_active_resource_budgets_block")
    _assert_calls(prompts._format_active_resource_budgets_block, "format_evidence_float")
    _assert_calls(llm_bridge.LLMBridge.plan, "render_custom_loss_inventory")
    imports = [
        node
        for node in ast.walk(_tree(llm_bridge.LLMBridge.plan))
        if isinstance(node, ast.ImportFrom)
        and any(alias.name == "render_custom_loss_inventory" for alias in node.names)
    ]
    (selected_import,) = imports
    assert selected_import.module is not None
    module = importlib.import_module(selected_import.module)
    return prompts.format_evidence_float, module.render_custom_loss_inventory


def _selected_sources() -> set[Path]:
    pending = list(_body_roots())
    seen: set[Callable] = set()
    sources: set[Path] = set()
    while pending:
        function = inspect.unwrap(pending.pop())
        if function in seen:
            continue
        seen.add(function)
        source = inspect.getsourcefile(function)
        assert source is not None
        sources.add(Path(source).resolve())
        references = inspect.getclosurevars(function)
        for value in (*references.globals.values(), *references.nonlocals.values()):
            if inspect.isfunction(value):
                helper_source = inspect.getsourcefile(inspect.unwrap(value))
                if helper_source is not None and Path(helper_source).resolve().is_relative_to(
                    SRC_ROOT
                ):
                    pending.append(value)
    return sources


def test_planner_assembly_covers_selected_body_function_sources(monkeypatch: pytest.MonkeyPatch):
    """A removed owner or extracted named function must fail before identity reuse."""
    captured: list[Mapping[str, bytes]] = []
    real = planner_strategy.source_fingerprint

    def recording(sources: Mapping[str, bytes]) -> str:
        captured.append(sources)
        return real(sources)

    monkeypatch.setattr(planner_strategy, "source_fingerprint", recording)
    planner_strategy.resolve_planner_strategy("native-timing-v1")
    _, assembly = captured
    hashed = {(AGENT_ROOT / label).resolve() for label in assembly}
    missing = _selected_sources() - hashed
    assert not missing, (
        f"planner assembly misses selected body sources: {sorted(str(p.relative_to(SRC_ROOT)) for p in missing)}"
    )
