"""Template inputs must be repaired before they can become generated source."""

from copy import deepcopy
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from agent.schemas.implementor import ImplementorInput
from agent.schemas.proposal import ProposalOutput
from agent.schemas.protocols.ml_model_propose_to_ml_model_impl import local_full_spec
from nodes.ml_model_implementor import MLModelImplementor
from nodes.ml_model_implementor.ml_model_implementor import _assemble_plugin
from tests.helpers.probe_seed import PROBE_SEED

from .test_preflight_advisory import (
    FAKE_COMPARISON_OUTPUT,
    FAKE_GOOD_DRAFT,
    FAKE_REASONING_OUTPUT,
    _agent,
    _legacy_input,
    _pipeline_input,
)

pytestmark = pytest.mark.usefixtures("synthetic_dataset_profile")
_PREFLIGHT = "nodes.ml_model_proposal_agent.ml_model_proposal_agent._run_preflight_check"


def draft(model, train):
    raw = deepcopy(FAKE_GOOD_DRAFT)
    raw["baseline_config"] = {"model_config": model, "train_config": train}
    return raw


@pytest.mark.parametrize(
    "model, train, path",
    [
        ({}, {"segmentation_size": True}, "train_config.segmentation_size"),
        ({}, {"segmentation_size": "24"}, "train_config.segmentation_size"),
        ({}, {"segmentation_size": 24.5}, "train_config.segmentation_size"),
        ({}, {"segmentation_size": 0}, "train_config.segmentation_size"),
        ({}, {"segmentation_size": []}, "train_config.segmentation_size"),
        ({}, {"segmentation_size": 24}, "segmentation_size"),
        ({"batch_size": True}, {}, "model_config.batch_size"),
        ({"batch_size": None}, {}, "model_config.batch_size"),
        ({"batch_size": "1; import os"}, {}, "model_config.batch_size"),
        ({"batch_size": 1.5}, {}, "model_config.batch_size"),
        ({"batch_size": []}, {}, "model_config.batch_size"),
        ({"batch_size": -2}, {}, "model_config.batch_size"),
    ],
)
@pytest.mark.parametrize("pipeline", [True, False])
def test_template_values_cannot_escape_structural_repair(tmp_path, model, train, path, pipeline):
    """Without the fix invalid effective values reach advisory/implementation."""
    bad = draft(model, train)
    good = draft({"batch_size": 3}, {"segmentation_size": 20})
    bridge = MagicMock()
    bridge.generate_text.return_value = "reasoning"
    bridge.generate.side_effect = (
        [FAKE_COMPARISON_OUTPUT, FAKE_REASONING_OUTPUT, bad, good] if pipeline else [bad]
    )
    with patch(_PREFLIGHT, return_value=None) as preflight:
        if pipeline:
            result = _agent(bridge).run(_pipeline_input(tmp_path))
            assert bridge.generate.call_count == 4
            assert path in bridge.generate.call_args.args[1]
            assert result.baseline_config == good["baseline_config"]
            assert preflight.call_args.args[1] is result
            preflight.assert_called_once()
        else:
            with pytest.raises(ValidationError, match=path):
                _agent(bridge).run(_legacy_input(tmp_path))
            preflight.assert_not_called()
            assert bridge.generate.call_count == 1


@pytest.mark.parametrize(
    "model, train, segmentation, batch",
    [
        ({}, {}, None, 1),
        ({}, {"segmentation_size": 20, "batch_size": 7}, 20, 7),
        (
            {"segmentation_size": 16, "batch_size": 3},
            {"segmentation_size": True, "batch_size": 7},
            16,
            3,
        ),
        ({"segmentation_size": None}, {"segmentation_size": True}, None, 1),
        ({}, {"segmentation_size": None}, None, 1),
        ({"batch_size": "8"}, {"batch_size": 7}, None, 8),
        ({"batch_size": 8.0}, {}, None, 8),
        ({"batch_size": 2048}, {}, None, 2048),
    ],
)
def test_valid_old_records_keep_precedence_omissions_and_typed_generated_defaults(
    tmp_path, model, train, segmentation, batch
):
    """Execute the actual generated class; bad raw interpolation changes its default type."""
    raw = draft(model, train)
    proposal = ProposalOutput.model_validate(raw)
    assert proposal.baseline_config == raw["baseline_config"]
    transported = local_full_spec(proposal, _pipeline_input(tmp_path).storage)
    reloaded = ImplementorInput.model_validate_json(transported.model_dump_json())
    source = _assemble_plugin(reloaded, {})
    namespace = {}
    exec(compile(source, "<generated-template>", "exec"), namespace)
    config_class = namespace["PLUGIN_CONFIG_CLASS"]
    config = config_class(**({"segmentation_size": 12} if segmentation is None else {}))
    assert config.batch_size == batch
    assert type(config.batch_size) is int
    if segmentation is None:
        assert config_class.model_fields["segmentation_size"].is_required()
    else:
        assert config.segmentation_size == segmentation
    assert reloaded.baseline_config == raw["baseline_config"]


@pytest.mark.parametrize(
    "baseline",
    [
        {"train_config": {"segmentation_size": True}},
        {"model_config": {"batch_size": "1; import os"}},
        {"model_config": {"batch_size": None}},
        {"model_config": []},
        {"train_config": []},
    ],
)
def test_direct_implementation_refuses_before_effects(tmp_path, baseline):
    """Archive transport is permissive; execution rechecks before bridge/filesystem effects."""
    inp = ImplementorInput(
        model_name="template_fixture",
        model_description="test",
        mathematical_definition="test",
        baseline_config=baseline,
        storage=_pipeline_input(tmp_path).storage,
    )
    bridge = MagicMock()
    agent = MLModelImplementor(
        bridge_factory=lambda **kw: bridge,
        capability_index_path=str(tmp_path / "capabilities.json"),
        probe_seed=PROBE_SEED,
    )
    before = sorted(tmp_path.rglob("*"))
    with pytest.raises(ValueError, match="baseline_config"):
        agent.run(inp)
    assert not bridge.mock_calls
    assert sorted(tmp_path.rglob("*")) == before
    with pytest.raises(ValueError, match="baseline_config"):
        _assemble_plugin(inp, {})


def test_registered_reuse_retains_schema_owned_template_values(tmp_path):
    """Reuse executes no generated template and must retain registered-schema freedom."""
    raw = draft(
        {"model_name": "registered_fixture", "batch_size": "schema-owned"},
        {"segmentation_size": True},
    )
    output = ProposalOutput.model_validate(raw)
    assert output.baseline_config == raw["baseline_config"]
    transported = local_full_spec(output, _pipeline_input(tmp_path).storage)
    transported.validate_for_implementation()


def test_archived_null_model_section_remains_readable_but_generation_refuses(tmp_path):
    raw = draft(None, {})
    output = ProposalOutput.model_validate(raw)
    assert output.baseline_config["model_config"] is None
    with pytest.raises(ValidationError, match="model_config must be an object"):
        ProposalOutput.model_validate(raw, context={"implementation_bound": True})
    transported = local_full_spec(output, _pipeline_input(tmp_path).storage)
    with pytest.raises(ValueError, match="model_config must be an object"):
        transported.validate_for_implementation()
