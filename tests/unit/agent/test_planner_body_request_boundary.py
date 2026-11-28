"""Real planner requests reach the identity-bound body rendering branches (#1627)."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from agent import planner_strategy
from agent.prompt_templates import proposal
from agent.schemas.custom_loss_contract import CustomLossInventory
from core.capability_registry import CapabilityMetadata
from tests.helpers.llm_boundary_recorder import BoundaryRecorderBridge
from tests.helpers.tuner_prompt_fixtures import planner_kwargs


@pytest.mark.parametrize("budget", ["absent", "precise"])
@pytest.mark.parametrize("inventory_state", ["absent", "empty", "unavailable", "populated"])
@pytest.mark.parametrize("selection", ["native-timing-v1", "installed-body-fixture-v1"])
def test_planner_request_reaches_budget_and_selected_inventory_renderers(
    monkeypatch, budget, inventory_state, selection
):
    """Dropping a helper call or re-reading eligibility loses a recorded request fact."""

    def unexpected_registry_read(*args, **kwargs):
        pytest.fail("planner renderer re-read metadata instead of its resolved inventory")

    monkeypatch.setattr(proposal, "live_loss_metadata", unexpected_registry_read)
    native = planner_strategy.resolve_planner_strategy("native-timing-v1")
    installed = replace(native, identity=native.identity.model_copy(update={"name": selection}))
    entry = SimpleNamespace(name=selection, load=lambda: lambda: installed)
    monkeypatch.setattr(planner_strategy, "entry_points", lambda **kwargs: [entry])
    arguments = planner_kwargs()
    arguments.update(
        planner_strategy=selection,
        expected_planner_strategy=planner_strategy.resolve_planner_strategy(selection).identity,
    )
    arguments.update(
        dict.fromkeys(
            (
                "trial_vram_budget_gb",
                "formal_vram_budget_gb",
                "trial_time_budget_minutes",
                "formal_time_budget_minutes",
                "last_vram_estimate_gb",
                "last_time_estimate_minutes",
                "last_batch_size",
                "last_mode",
            )
        )
    )
    if budget == "precise":
        arguments.update(
            trial_vram_budget_gb=0.12345678901234566,
            trial_time_budget_minutes=1.0000000000000002,
            last_vram_estimate_gb=1e-12,
        )
    inventory = None
    if inventory_state != "absent":
        entries = (
            (
                CapabilityMetadata(
                    name="fixture_loss",
                    capability_type="loss",
                    file_path="fixture_loss.py",
                    created_at="2026-01-01",
                    description="Resolved compatible loss.",
                    source_iteration="fixture",
                    mathematical_definition="mean(abs(prediction - target))",
                ),
            )
            if inventory_state == "populated"
            else ()
        )
        inventory = CustomLossInventory(
            composed=True,
            entries=entries,
            unavailable_reason="fixture restriction" if inventory_state == "unavailable" else None,
        )
    arguments["custom_loss_inventory"] = inventory
    bridge = BoundaryRecorderBridge()
    bridge.plan(**arguments)
    assert len(bridge.captures) == 1
    method, label, system, user = bridge.captures[0]
    assert (method, label) == ("_chat_json", "tuner.planner")
    assert "{available_losses_block}" not in system
    if budget == "absent":
        assert "[CONFIGURED RESOURCE BUDGETS" not in user
        assert "[PRIOR ATTEMPT EVIDENCE" not in user
    else:
        assert "Trial: VRAM 0.12345678901234566 GiB; time 1.0000000000000002 min" in user
        assert "Formal: VRAM not supplied; time not supplied" in user
        assert "VRAM estimate: 1e-12 GiB" in user
    if inventory_state == "absent":
        assert "No custom losses registered yet.\n" in system
    elif inventory_state == "empty":
        assert "No custom losses registered yet — propose a new one" in system
    elif inventory_state == "unavailable":
        assert "Custom losses are unavailable for this run: fixture restriction." in system
    else:
        assert "### `fixture_loss` (source: fixture)" in system
        assert "```\nmean(abs(prediction - target))\n```" in system
