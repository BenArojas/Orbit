"""Streaming SSE reader for OpenAI Responses and OpenRouter / Vercel AI Gateway Chat Completions."""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from models.agent_runtime import ProviderSelection

StreamEvent = tuple[str, Any]


def _parse_openai_sse_event(data: str, calls: list[tuple[str, str]]) -> tuple[str | None, bool]:
    payload = json.loads(data)
    kind = payload.get("type")
    if kind == "response.output_text.delta":
        delta = payload.get("delta")
        return (delta if isinstance(delta, str) and delta else None), False
    if kind == "response.output_item.done":
        item = payload.get("item") or {}
        if item.get("type") == "function_call" and isinstance(item.get("name"), str):
            calls.append((item["name"], str(item.get("arguments") or "{}")))
        return None, False
    if kind == "response.completed":
        return None, True
    if kind in {"response.incomplete", "response.failed", "error"}:
        from services.agent_provider import ProviderOutputLimit, ProviderUnavailable
        details = (payload.get("response") or {}).get("incomplete_details") or {}
        raise ProviderOutputLimit if details.get("reason") == "max_output_tokens" else ProviderUnavailable
    return None, False


def _merge_chat_tool_deltas(raw_calls: list[dict[str, Any]], acc: dict[int, list[str]]) -> None:
    for pos, call in enumerate(raw_calls):
        idx = int(call.get("index", pos))
        fn = call.get("function") or {}
        slot = acc.setdefault(idx, ["", ""])
        if isinstance(fn.get("name"), str):
            slot[0] += fn["name"]
        if isinstance(fn.get("arguments"), str):
            slot[1] += fn["arguments"]


def _parse_chat_sse_event(data: str, tool_acc: dict[int, list[str]]) -> tuple[str | None, bool]:
    if data == "[DONE]":
        return None, True
    payload = json.loads(data)
    if payload.get("error"):
        from services.agent_provider import ProviderUnavailable
        raise ProviderUnavailable
    choices = payload.get("choices") or []
    if not choices:
        return None, False
    first = choices[0]
    reason = first.get("finish_reason")
    if reason == "length":
        from services.agent_provider import ProviderOutputLimit
        raise ProviderOutputLimit
    delta_obj = first.get("delta") or {}
    if delta_obj.get("tool_calls"):
        _merge_chat_tool_deltas(delta_obj["tool_calls"], tool_acc)
    content = delta_obj.get("content")
    done = reason in {"stop", "tool_calls", "function_call"}
    return (content if isinstance(content, str) and content else None), done


async def _iter_sse_events(resp: httpx.Response, *, direct: bool) -> AsyncIterator[StreamEvent]:
    from services.agent_provider import ProviderOutputLimit, ProviderUnavailable

    total_chars = 0
    openai_calls: list[tuple[str, str]] = []
    chat_calls: dict[int, list[str]] = {}
    async for raw_line in resp.aiter_lines():
        line = raw_line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data:
            continue
        delta, done = (
            _parse_openai_sse_event(data, openai_calls)
            if direct
            else _parse_chat_sse_event(data, chat_calls)
        )
        if delta:
            total_chars += len(delta)
            if total_chars > 5000:
                raise ProviderOutputLimit
            yield ("delta", delta)
        if done:
            break
    calls = tuple(openai_calls) if direct else tuple((v[0], v[1]) for _, v in sorted(chat_calls.items()) if v[0])
    if calls:
        yield ("calls", calls)
    elif total_chars == 0:
        raise ProviderUnavailable


async def stream_provider_events(
    task: str, context: dict[str, Any], *, key: str, connection: ProviderSelection, transport: Any = None,
) -> AsyncIterator[StreamEvent]:
    """Stream text deltas or tool-call tuples from the fixed provider endpoint."""
    from services.agent_provider import (
        Provider, ProviderOutputLimit, ProviderUnavailable, _chat_body, _chat_result, _responses_body, _responses_result,
    )

    direct = connection.provider == "openai"
    base = _responses_body(task, context, connection) if direct else _chat_body(task, context, connection)
    body = {**base, "stream": True}
    headers = {"Authorization": f"Bearer {key}", "Accept": "text/event-stream"}
    try:
        async with asyncio.timeout(30):
            async with httpx.AsyncClient(
                transport=transport, timeout=20, trust_env=False, follow_redirects=False,
            ) as client:
                async with client.stream("POST", Provider.endpoints[connection.provider], json=body, headers=headers) as resp:
                    resp.raise_for_status()
                    if "application/json" in resp.headers.get("content-type", ""):
                        res = (_responses_result if direct else _chat_result)(json.loads(await resp.aread()))
                        if res.calls:
                            yield ("calls", res.calls)
                        elif res.text:
                            yield ("delta", res.text)
                        return
                    async for event in _iter_sse_events(resp, direct=direct):
                        yield event
    except ProviderOutputLimit:
        raise
    except (TimeoutError, httpx.HTTPError, ValueError, AttributeError, TypeError, LookupError):
        raise ProviderUnavailable from None


async def stream_provider_task(
    task: str,
    context: dict[str, Any],
    *,
    key: str,
    connection: ProviderSelection,
    transport: Any = None,
) -> AsyncIterator[str]:
    async for kind, payload in stream_provider_events(
        task, context, key=key, connection=connection, transport=transport,
    ):
        if kind == "delta":
            yield payload
