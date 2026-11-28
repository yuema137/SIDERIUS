"""Preserve the first normalized refusal without admitting lossy responses."""

import pytest
from pydantic_ai.messages import BinaryContent, FilePart, ModelResponse, ToolCallPart

from agent.llm_transport.requests import JSON_TOOL
from agent.llm_transport.responses import normalize

UNSUPPORTED = FilePart(BinaryContent(data=b"private-provider-content", media_type="image/png"))
CALL = ToolCallPart("inspect", {"name": "candidate"}, "tool_1")
INCOMPLETE = "Incomplete provider response: 'length'"
UNREPRESENTABLE = "Unsupported provider response content for the one-shot bridge contract"


@pytest.mark.parametrize(
    "parts,finish,json_mode,names,expected",
    [
        ([CALL, CALL], "length", None, {"inspect"}, INCOMPLETE),
        ([UNSUPPORTED, CALL], "length", None, {"inspect"}, INCOMPLETE),
        ([UNSUPPORTED], "stop", "object", set(), UNREPRESENTABLE),
        ([UNSUPPORTED, CALL], "stop", "tool", set(), UNREPRESENTABLE),
        (
            [UNSUPPORTED, ToolCallPart("inspect", "{private-args", "tool_1")],
            "stop",
            None,
            {"inspect"},
            UNREPRESENTABLE,
        ),
        ([UNSUPPORTED], "stop", None, set(), UNREPRESENTABLE),
        ([ToolCallPart(JSON_TOOL, {"value": 1}, "tool_1")], "length", "tool", set(), INCOMPLETE),
        ([], "length", "object", set(), INCOMPLETE),
        ([], "length", None, set(), INCOMPLETE),
    ],
)
def test_first_normalized_failure_survives_later_admission_checks(
    parts, finish, json_mode, names, expected
):
    response = normalize(
        ModelResponse(parts=parts, finish_reason=finish),
        {"usage": {"prompt_tokens": 13, "completion_tokens": 5, "total_tokens": 18}},
        json_mode=json_mode,
        tool_names=names,
        metadata={},
    )
    assert response.failure == expected
    assert "private" not in response.failure
    assert response.usage is not None
    assert response.usage.total_tokens == 18
