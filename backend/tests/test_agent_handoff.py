import json

import pytest

from domain.agent_handoff import review_answer
from models.agent_review import ReviewSnapshot
from models.agent_runtime import ProviderSelection
from services.agent_provider import _chat_body


def test_luna_review_schema_lists_only_supplied_choices():
    connection = ProviderSelection(provider="vercel")
    packet = {"controls": {"actions": {"openChart": "Open the chart"}}}
    body = _chat_body("review", {"input": json.dumps(packet)}, connection)
    schema = body["response_format"]["json_schema"]
    assert schema["strict"] and schema["schema"]["properties"]["action"]["enum"] == ["openChart", None]
    assert "response_format" not in _chat_body("review", {"input": "{}"}, connection)


@pytest.mark.parametrize("choice", ["openChart", "editPlan", "submit", None, {"openChart": True}])
def test_unavailable_actions_are_never_forwarded(choice):
    snapshot = ReviewSnapshot(status="ready", label="Setup")
    answer = json.dumps({"answer": "Check price.", "action": choice})
    assert review_answer(answer, ["openChart"], snapshot) == ("Check price.", "openChart" if choice == "openChart" else None)
