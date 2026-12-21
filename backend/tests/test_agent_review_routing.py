import json

import httpx
import pytest

from models.agent_runtime import ProviderSelection
from services.agent_provider import Provider, ProviderOutputLimit, ProviderUnavailable, _chat_body, _responses_body


GEMINI = "google/gemini-3.1-flash-lite"
DEEPSEEK = "deepseek/deepseek-v4-flash"
TOOLS = [{"type": "function", "name": "lookup", "description": "Look up data", "parameters": {"type": "object"}}]


def _reply(model, upstream):
    return {
        "id": "gen1", "generationId": "gen1", "model": model, "provider": upstream,
        "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "Missing evidence.",
            "provider_metadata": {"gateway": {
                "generationId": "gen1", "enabledZeroDataRetention": True,
                "routing": {"resolvedProvider": upstream, "finalProvider": upstream,
                            "modelAttemptCount": 1, "totalProviderAttemptCount": 1},
            }},
        }}],
    }


async def _review(model, reply, sent):
    def respond(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=reply)

    provider = Provider(transport=httpx.MockTransport(respond))
    connection = ProviderSelection(provider="vercel", model=model)
    return await provider.run("review", {"input": "What is missing?"}, key="fake", connection=connection)


@pytest.mark.parametrize(("model", "upstream", "limit"), [
    (GEMINI, "vertex", 600),
    (DEEPSEEK, "baseten", 1200),
    ("anthropic/claude-haiku-4.5", "anthropic", 600),
])
async def test_review_pins_and_accepts_only_selected_route(model, upstream, limit):
    sent = []
    result = await _review(model, _reply(model, upstream), sent)
    assert result.text == "Missing evidence."
    body, = sent
    assert body["providerOptions"] == {"gateway": {"only": [upstream], "zeroDataRetention": True}}
    assert body["max_tokens"] == limit
    assert "tools" not in body and "reasoning_effort" not in body


@pytest.mark.parametrize(("model", "upstream"), [(GEMINI, "vertex"), (DEEPSEEK, "baseten")])
@pytest.mark.parametrize("failure", ["publisher", "fallback", "retention", "length"])
async def test_invalid_review_is_rejected_without_retry(model, upstream, failure):
    reply = _reply(model, model.partition("/")[0] if failure == "publisher" else upstream)
    choice = reply["choices"][0]
    gateway = choice["message"]["provider_metadata"]["gateway"]
    if failure == "fallback":
        gateway["routing"]["totalProviderAttemptCount"] = 2
    elif failure == "retention":
        gateway["enabledZeroDataRetention"] = False
    elif failure == "length":
        choice["finish_reason"] = "length"
    sent = []
    with pytest.raises(ProviderOutputLimit if failure == "length" else ProviderUnavailable):
        await _review(model, reply, sent)
    assert len(sent) == 1


@pytest.mark.parametrize("gateway", ["vercel", "openrouter"])
def test_luna_reasoning_override_requires_gateway_chat_tools(gateway):
    connection = ProviderSelection(provider=gateway, model="openai/gpt-6-luna", custom_tools=True)
    body = _chat_body("chat", {"input": "Explain", "tools": TOOLS}, connection)
    assert body["reasoning_effort"] == "none" and body["tools"][0]["function"]["name"] == "lookup"
    assert "reasoning_effort" not in _chat_body("chat", {"input": "Explain"}, connection)
    direct = ProviderSelection(provider="openai", model="gpt-6-luna", custom_tools=True)
    assert "reasoning_effort" not in _responses_body("chat", {"input": "Explain", "tools": TOOLS}, direct)


@pytest.mark.parametrize(("gateway", "task", "limit"), [
    ("vercel", "chat", 1200), ("openrouter", "chat", 600), ("vercel", "critique", 600),
])
def test_deepseek_budget_is_scoped(gateway, task, limit):
    connection = ProviderSelection(provider=gateway, model=DEEPSEEK)
    body = _chat_body(task, {"input": "Explain"}, connection)
    assert body["max_tokens"] == limit and "reasoning_effort" not in body


@pytest.mark.parametrize("task", ["chat", "review"])
async def test_direct_incomplete_answer_never_surfaces_partial_text(task):
    sent = []

    def respond(request):
        sent.append(request)
        return httpx.Response(200, json={
            "status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "partial"}]}],
        })

    provider = Provider(transport=httpx.MockTransport(respond))
    with pytest.raises(ProviderOutputLimit):
        await provider.run(task, {"input": "Explain"}, key="fake", connection=ProviderSelection())
    assert len(sent) == 1
