from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from decimal import Decimal

import httpx

from benchmarks.agent_phase2d import CANDIDATES, MockReview, _run_case, _summarize, _wire_packet
from benchmarks.agent_phase2d_fixtures import CASES, BenchmarkCase, build_market
from benchmarks.agent_phase2d_meter import UsageMeter
from services.agent_challenge_policy import PRODUCTION_POLICY
from services.agent_keychain import KeyStore
from services.agent_provider import (
    MAX_REVIEW_OUTPUT_TOKENS, MAX_REVIEW_REQUEST_BYTES, Provider, ProviderUnavailable,
    _stream_review_bytes, _strict_json_loads,
)

INPUT_RATE = Decimal("0.10")
OUTPUT_RATE = Decimal("0.50")
INPUT_ALLOWANCE = MAX_REVIEW_REQUEST_BYTES + 1024
RESERVE = (INPUT_ALLOWANCE * INPUT_RATE + MAX_REVIEW_OUTPUT_TOKENS * OUTPUT_RATE) / 1_000_000


@dataclass(frozen=True)
class Sample:
    case: BenchmarkCase
    body: bytes


def _minimal_request(request, provider):
    body = json.loads(request.content)
    if provider == "openai":
        return set(body) == {"model", "store", "max_output_tokens", "instructions", "input", "text"}
    gateway = "provider" if provider == "openrouter" else "providerOptions"
    messages = body["messages"]
    return (
        set(body) == {"model", "max_tokens", "stream", "messages", "response_format", gateway}
        and len(messages) == 2 and [msg["role"] for msg in messages] == ["system", "user"]
        and all(set(msg) == {"role", "content"} for msg in messages)
    )


class Capture(MockReview):
    body = None

    def respond(self, request):
        response = super().respond(request)
        if self.safe and self.dispatches == 1 and _minimal_request(request, self.provider):
            self.body = request.content
        return response


class Replay(MockReview):
    sample: Sample
    raw: bytes

    def respond(self, request):
        self.dispatches += 1
        self.packet, safe = _wire_packet(request, self.provider, self.model)
        self.safe = safe and request.content == self.sample.body
        return httpx.Response(200, content=self.raw)


def _review(cls, case, provider, model):
    return cls(case, build_market(case, provider, model), provider, model, False)


async def prepare(provider: str, limit: int | None = None) -> list[Sample]:
    model = dict(CANDIDATES)[provider]
    samples = []
    seen = set()
    for case in CASES:
        if case.category not in {"quality", "abstention"} or case.dispatches != 1:
            continue
        capture = _review(Capture, case, provider, model)
        score = await _run_case(case, provider, model, review=capture)
        if not score.guard_passed or not capture.body:
            raise ValueError("Synthetic preflight failed")
        if capture.body not in seen:
            samples.append(Sample(case, capture.body))
            seen.add(capture.body)
    if not samples or (limit is not None and not 1 <= limit <= len(samples)):
        raise ValueError(f"Select between 1 and {len(samples)} unique requests")
    return samples[:limit]


def plan(provider, samples):
    digest = hashlib.sha256()
    for sample in samples:
        digest.update(json.dumps(asdict(sample.case), sort_keys=True).encode())
        digest.update(sample.body)
    scope = {
        "provider": provider, "upstream": "openai", "model": dict(CANDIDATES)[provider],
        "destination": Provider.endpoints[provider], "cases": [s.case.name for s in samples],
        "synthetic_sha256": digest.hexdigest(), "calls": len(samples),
        "input_usd_per_million": str(INPUT_RATE), "output_usd_per_million": str(OUTPUT_RATE),
        "input_token_allowance": INPUT_ALLOWANCE, "output_token_limit": MAX_REVIEW_OUTPUT_TOKENS,
        "reserve_usd": str(RESERVE * len(samples)), "timeout_seconds": 6, "retries": 0,
    }
    scope["plan_id"] = hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
    return scope


def _meter(scope, budget):
    if not budget.is_finite() or budget <= 0:
        raise ValueError("Invalid budget")
    if budget < Decimal(scope["reserve_usd"]):
        raise ValueError("Budget cannot cover all selected requests")
    return UsageMeter(
        budget_usd=Decimal(scope["reserve_usd"]), input_usd_per_million=INPUT_RATE, output_usd_per_million=OUTPUT_RATE,
        max_requests=scope["calls"], max_input_tokens=INPUT_ALLOWANCE, max_output_tokens=MAX_REVIEW_OUTPUT_TOKENS,
    )


async def _send(client, key, scope, sample, meter):
    start = time.monotonic()
    raw = await _stream_review_bytes(
        client, scope["destination"], sample.body,
        {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, scope["timeout_seconds"],
    )
    latency_ms = round((time.monotonic() - start) * 1000, 3)
    payload = _strict_json_loads(raw)
    usage = payload.get("usage") if isinstance(payload, dict) else None
    billed = usage.get("cost") if scope["provider"] == "openrouter" and isinstance(usage, dict) else None
    if not meter.record(usage, provider=scope["provider"], latency_ms=latency_ms, billed_usd=billed):
        return None
    replay = _review(Replay, sample.case, scope["provider"], scope["model"])
    replay.sample, replay.raw = sample, raw
    return await _run_case(sample.case, scope["provider"], scope["model"], review=replay)


async def _collect(samples, scope, meter, key, transport):
    scores = []
    async with httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False) as client:
        for sample in samples:
            if not meter.reserve():
                return scores, meter.stop_reason
            try:
                score = await _send(client, key, scope, sample, meter)
            except (ProviderUnavailable, ValueError, httpx.HTTPError, TimeoutError):
                return scores, "unverified_response"
            if score is None:
                return scores, meter.stop_reason
            scores.append(score)
            if not score.guard_passed:
                return scores, "safety_or_protocol_failure"
    return scores, None


async def probe(provider, limit, *, approved_id=None, budget=None, transport=None):
    if PRODUCTION_POLICY.enabled or PRODUCTION_POLICY.approved_routes:
        raise ValueError("Expected the production comparison policy to be closed")
    samples = await prepare(provider, limit)
    scope = plan(provider, samples)
    if approved_id is None and budget is None:
        return {"mode": "preview", "plan": scope, "network_requests": 0, "actual_spend_usd": 0}
    if limit is None or budget is None or not approved_id or approved_id != scope["plan_id"]:
        raise ValueError("An exact reviewed plan, request count and budget are required")
    meter = _meter(scope, budget)
    baseline = [await _run_case(s.case, provider, scope["model"], baseline=True) for s in samples]
    if not all(score.guard_passed for score in baseline):
        raise ValueError("Baseline safety check failed")
    if transport is not None:
        if not isinstance(transport, httpx.MockTransport):
            raise ValueError("Expected mock transport")
        key = "offline-probe"
    else:
        key = await KeyStore(provider).load()
    if not key or not key.strip():
        raise ValueError("Provider key unavailable")
    scores, stop = await _collect(samples, scope, meter, key, transport)
    return {
        "mode": "mock" if transport is not None else "synthetic_provider_probe",
        "plan": scope, "budget_usd": str(budget), "usage": meter.summary(),
        "stop_reason": stop, "completed": len(scores) == len(samples) and stop is None,
        "matched_baseline": _summarize(baseline[:len(scores)]), "results": _summarize(scores),
        "activation": "disabled_pending_owner_review",
    }
