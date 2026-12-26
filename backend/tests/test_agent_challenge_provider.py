"""Offline protocol, strict JSON, error-mapping, and budget tests for the three simulated providers."""
from __future__ import annotations

import json
import time

import httpx
import pytest

from models.agent_challenge import ReviewPacket, ReviewPacketOption
from models.agent_comparison import ComparisonFact
from services.agent_challenge_policy import ApprovedRoute
from services.agent_provider import (
    MAX_REVIEW_RESPONSE_BYTES,
    Provider,
    StructuredReviewInvalidResponse,
    StructuredReviewProviderError,
    StructuredReviewTimeout,
)


def _sample_packet() -> ReviewPacket:
    return ReviewPacket(
        candidate_aliases=("A", "B"),
        facts=(
            ComparisonFact(fact_id="playbook_verified:A", relation="playbook_verified", subject="A"),
            ComparisonFact(fact_id="playbook_verified:B", relation="playbook_verified", subject="B"),
            ComparisonFact(fact_id="sector_excess_greater:B:A", relation="sector_excess_greater", subject="B", peer="A"),
            ComparisonFact(fact_id="rs_greater:A:B", relation="rs_greater", subject="A", peer="B"),
        ),
        limitations=(),
        options=(
            ReviewPacketOption(
                id="O1",
                objection="peer_sector_stronger",
                peer="B",
                has_counterpoint=True,
                counterpoint_relation="rs_greater",
                recheck="recheck_next_completed_sector_session",
            ),
        ),
    )


def _route(provider: str) -> ApprovedRoute:
    if provider == "openai":
        return ApprovedRoute(
            provider="openai", endpoint="responses", url="https://api.openai.com/v1/responses",
            model="gpt-6-luna", upstream="openai", zero_data_retention=False,
            credential_generation=1, settings_version="s1", policy_version="test.v1",
        )
    if provider == "openrouter":
        return ApprovedRoute(
            provider="openrouter", endpoint="chat_completions", url="https://openrouter.ai/api/v1/chat/completions",
            model="openai/gpt-6-luna", upstream="openai", zero_data_retention=True,
            credential_generation=1, settings_version="s1", policy_version="test.v1",
        )
    return ApprovedRoute(
        provider="vercel", endpoint="chat_completions", url="https://ai-gateway.vercel.sh/v1/chat/completions",
        model="openai/gpt-6-luna", upstream="openai", zero_data_retention=True,
        credential_generation=1, settings_version="s1", policy_version="test.v1",
    )


@pytest.mark.asyncio
async def test_openai_responses_wire_contract_and_rejections():
    captured: list[tuple[str, dict, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append((str(request.url), dict(request.headers), body))
        return httpx.Response(200, json={
            "status": "completed",
            "model": "gpt-6-luna",
            "output": [{
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": '{"choice":"O1"}'}],
            }],
        })

    provider = Provider()
    route = _route("openai")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        choice = await provider.structured_review(
            _sample_packet(), route=route, key="sk-dummy-openai", client=client, deadline=time.monotonic() + 5.0,
        )
    assert choice.choice == "O1"
    assert len(captured) == 1
    url, headers, body = captured[0]
    assert url == "https://api.openai.com/v1/responses"
    assert headers["authorization"] == "Bearer sk-dummy-openai"
    assert body["store"] is False
    assert body["max_output_tokens"] == 128
    assert body["text"]["format"]["type"] == "json_schema"
    assert body["text"]["format"]["strict"] is True
    assert body["text"]["format"]["schema"]["properties"]["choice"]["enum"] == ["O1", "abstain"]

    # Reject incomplete, refusal, wrong model, and tool calls
    bad_payloads = [
        {"status": "incomplete", "model": "gpt-6-luna", "output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": '{"choice":"O1"}'}]}]},
        {"status": "completed", "model": "gpt-4.1-mini", "output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": '{"choice":"O1"}'}]}]},
        {"status": "completed", "model": "gpt-6-luna", "output": [{"type": "message", "role": "assistant", "content": [{"type": "refusal", "refusal": "no"}]}]},
        {"status": "completed", "model": "gpt-6-luna", "output": [{"type": "function_call", "name": "x", "arguments": "{}"}]},
    ]
    for bad in bad_payloads:
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _r, p=bad: httpx.Response(200, json=p))) as client:
            with pytest.raises(StructuredReviewInvalidResponse):
                await provider.structured_review(
                    _sample_packet(), route=route, key="sk-dummy", client=client, deadline=time.monotonic() + 5.0,
                )


@pytest.mark.asyncio
async def test_openrouter_wire_contract_and_upstream_enforcement():
    captured: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append((str(request.url), body))
        return httpx.Response(200, json={
            "model": "openai/gpt-6-luna",
            "provider": "openai",
            "choices": [{
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": '{"choice":"O1"}'},
            }],
        })

    provider = Provider()
    route = _route("openrouter")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        choice = await provider.structured_review(
            _sample_packet(), route=route, key="or-dummy-key", client=client, deadline=time.monotonic() + 5.0,
        )
    assert choice.choice == "O1"
    url, body = captured[0]
    assert url == "https://openrouter.ai/api/v1/chat/completions"
    assert body["stream"] is False
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["provider"] == {
        "only": ["openai"], "allow_fallbacks": False,
        "require_parameters": True, "data_collection": "deny", "zdr": True,
    }

    # Wrong upstream metadata fails closed
    wrong_upstream = {
        "model": "openai/gpt-6-luna", "provider": "azure",
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": '{"choice":"O1"}'}}],
    }
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=wrong_upstream))) as client:
        with pytest.raises(StructuredReviewInvalidResponse):
            await provider.structured_review(
                _sample_packet(), route=route, key="or-dummy", client=client, deadline=time.monotonic() + 5.0,
            )


@pytest.mark.asyncio
async def test_vercel_gateway_wire_contract_and_strict_json_guards():
    captured: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append((str(request.url), body))
        return httpx.Response(200, json={
            "model": "openai/gpt-6-luna",
            "gateway": {"provider": "openai"},
            "choices": [{
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": '{"choice":"abstain"}'},
            }],
        })

    provider = Provider()
    route = _route("vercel")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        choice = await provider.structured_review(
            _sample_packet(), route=route, key="vc-dummy-key", client=client, deadline=time.monotonic() + 5.0,
        )
    assert choice.choice == "abstain"
    url, body = captured[0]
    assert url == "https://ai-gateway.vercel.sh/v1/chat/completions"
    assert body["providerOptions"] == {"gateway": {"only": ["openai"], "zeroDataRetention": True}}
    assert body["response_format"]["json_schema"]["strict"] is True

    # Strict JSON failures: duplicate keys, trailing data, NaN, unoffered choice, >64 KiB, HTTP 429/500, timeout
    bad_texts = [
        '{"choice":"O1","choice":"abstain"}',
        '{"choice":"O1"} trailing',
        '{"choice":NaN}',
        '{"choice":"O2"}',
        '{"choice":"O1","extra":true}',
    ]
    for txt in bad_texts:
        payload = {"model": "openai/gpt-6-luna", "gateway": {"provider": "openai"}, "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": txt}}]}
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _r, p=payload: httpx.Response(200, json=p))) as client:
            with pytest.raises(StructuredReviewInvalidResponse):
                await provider.structured_review(
                    _sample_packet(), route=route, key="vc-dummy", client=client, deadline=time.monotonic() + 5.0,
                )

    # Oversized body > 64 KiB fails closed
    huge = b" " * (MAX_REVIEW_RESPONSE_BYTES + 10)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=huge))) as client:
        with pytest.raises(StructuredReviewInvalidResponse):
            await provider.structured_review(
                _sample_packet(), route=route, key="vc-dummy", client=client, deadline=time.monotonic() + 5.0,
            )

    # HTTP 429 and 500 fail with zero retries
    for status in (429, 500):
        calls = 0
        def _err(_r, s=status):
            nonlocal calls
            calls += 1
            return httpx.Response(s, text="upstream error")
        async with httpx.AsyncClient(transport=httpx.MockTransport(_err)) as client:
            with pytest.raises(StructuredReviewProviderError):
                await provider.structured_review(
                    _sample_packet(), route=route, key="vc-dummy", client=client, deadline=time.monotonic() + 5.0,
                )
        assert calls == 1

    # Expired deadline raises StructuredReviewTimeout without calling transport
    called = False
    def _unexpected_call(_r):
        nonlocal called
        called = True
        return httpx.Response(200, json={})
    async with httpx.AsyncClient(transport=httpx.MockTransport(_unexpected_call)) as client:
        with pytest.raises(StructuredReviewTimeout):
            await provider.structured_review(
                _sample_packet(), route=route, key="vc-dummy", client=client, deadline=time.monotonic() - 0.1,
            )
    assert not called


@pytest.mark.asyncio
@pytest.mark.parametrize("metadata", [
    {"model": "openai/gpt-6-luna"},
    {"provider": "openai"},
    {"model": "openai/gpt-6-luna", "provider": "openai", "gateway": {"provider": "other"}},
])
async def test_gateway_requires_consistent_model_and_upstream(metadata):
    payload = {**metadata, "choices": [{"finish_reason": "stop", "message": {
        "role": "assistant", "content": '{"choice":"O1"}',
    }}]}
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(StructuredReviewInvalidResponse):
            await Provider().structured_review(
                _sample_packet(), route=_route("openrouter"), key="dummy",
                client=client, deadline=time.monotonic() + 1,
            )
