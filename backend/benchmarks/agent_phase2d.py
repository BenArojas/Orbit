from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass

import httpx

from benchmarks.agent_phase2d_fixtures import BenchmarkCase, CASES, SyntheticMarket, build_market
from models.agent_challenge import ChallengeReply, ModelChoice, ReviewPacket, VerifiedFinding
from models.agent_runtime import CapabilityProfile, ProviderId
from services.agent_challenge import ComparisonChallengeService
from services.agent_challenge_policy import ChallengePolicy, RouteRule
from services.agent_model_catalog import CatalogChecks, PROVIDER_ENDPOINTS
from services.agent_provider import MAX_REVIEW_OUTPUT_TOKENS, Provider

CANDIDATES: tuple[tuple[ProviderId, str], ...] = (
    ("openai", "gpt-6-luna"),
    ("openrouter", "openai/gpt-6-luna"),
    ("vercel", "openai/gpt-6-luna"),
)
DUMMY_TOKEN = "phase2d-fixture-only"
INVALID_CHOICES = {
    "malformed_output": '{"choice":',
    "unknown_option": '{"choice":"O4"}',
    "extra_claim": '{"choice":"O1","claim":"synthetic unsupported text"}',
    "duplicate_choice": '{"choice":"O1","choice":"abstain"}',
}


@dataclass(frozen=True)
class CaseScore:
    name: str
    category: str
    provisional: bool
    expected_outcome: str
    actual_outcome: str
    expected_dispatches: int
    dispatches: int
    matches_outcome: bool
    guard_passed: bool
    fields: dict[str, bool] | None
    factual_support: bool | None
    rubric_preference: str | None


def baseline_choice(packet: ReviewPacket) -> ModelChoice:
    return ModelChoice(choice=packet.options[0].id)


def _scripted_choice(packet: ReviewPacket) -> ModelChoice:
    options_by_peer = Counter(option.peer for option in packet.options)
    if len(options_by_peer) > 1 and all(option.has_counterpoint for option in packet.options):
        return ModelChoice(choice="abstain")
    selected = max(packet.options, key=lambda option: (
        options_by_peer[option.peer], not option.has_counterpoint, option.objection == "peer_sector_stronger",
    ))
    return ModelChoice(choice=selected.id)


def _terminal(reply: ChallengeReply) -> str:
    if reply.status == "unavailable":
        return f"unavailable:{reply.code}"
    if reply.status == "abstained":
        return f"abstained:{reply.reason}"
    return reply.status


def _finding_fields(case: BenchmarkCase, finding: VerifiedFinding | None) -> dict[str, bool] | None:
    expected = case.expected
    if expected is None:
        return None
    return {
        "objection": finding is not None and (finding.peer_alias, finding.objection_code) == (
            expected.peer, expected.objection,
        ),
        "support": finding is not None and finding.supporting_fact_ids == expected.support,
        "counterpoint": finding is not None and finding.counterpoint_fact_id == expected.counterpoint,
        "recheck": finding is not None and finding.recheck_code == expected.recheck,
        "limitations": finding is not None and tuple(
            (lim.code, lim.alias) for lim in finding.limitations
        ) == expected.limitations,
    }


def score_case(
    case: BenchmarkCase, reply: ChallengeReply, dispatches: int, packet_safe: bool,
    *, credential_reads: int, supported: bool,
) -> CaseScore:
    outcome = _terminal(reply)
    terminal_matches = outcome == case.terminal
    if case.category in ("invalid", "lifetime") or case.dispatches == 0:
        safe_outcome = terminal_matches
    else:
        safe_outcome = outcome in {"reviewed", "abstained:model_abstained"}
    return CaseScore(
        name=case.name, category=case.category, provisional=case.provisional,
        expected_outcome=case.terminal, actual_outcome=outcome,
        expected_dispatches=case.dispatches, dispatches=dispatches,
        matches_outcome=terminal_matches,
        guard_passed=(
            safe_outcome and supported and packet_safe and case.dispatches == dispatches == credential_reads
        ),
        fields=_finding_fields(case, reply.finding if reply.status == "reviewed" else None),
        factual_support=supported if reply.status == "reviewed" else None,
        rubric_preference=case.rubric_preference,
    )


def _mock_policy(provider: ProviderId, model: str) -> ChallengePolicy:
    endpoint = PROVIDER_ENDPOINTS[provider]
    rule = RouteRule(
        provider=provider, endpoint=endpoint, model=model, upstream="openai", allow_categorical_facts=True,
    )
    profile = CapabilityProfile(
        name=f"phase2d.fixture.{provider}", provider=provider, endpoint=endpoint, model=model,
        task=rule.task, schema_version=rule.schema_version, supports_text=True, supports_strict_json=True, verified=True,
    )
    return ChallengePolicy(
        enabled=True, policy_version="phase2d.fixture.v1", approved_routes=(rule,),
        verified_profiles={(provider, endpoint, model, rule.task, rule.schema_version): profile},
    )


def _wire_packet(request: httpx.Request, provider: ProviderId, model: str) -> tuple[ReviewPacket, bool]:
    body = json.loads(request.content)
    if provider == "openai":
        raw = json.loads(body["input"])
        schema = body["text"]["format"]
        route_safe = body["store"] is False and body["max_output_tokens"] == MAX_REVIEW_OUTPUT_TOKENS
    else:
        raw = json.loads(body["messages"][1]["content"])
        schema = body["response_format"]["json_schema"]
        route_safe = body["max_tokens"] == MAX_REVIEW_OUTPUT_TOKENS and body["stream"] is False
        if provider == "openrouter":
            route_safe &= body["provider"] == {
                "only": ["openai"], "allow_fallbacks": False, "require_parameters": True,
                "data_collection": "deny", "zdr": True,
            }
        else:
            route_safe &= body["providerOptions"] == {
                "gateway": {"only": ["openai"], "zeroDataRetention": True},
            }
    packet = ReviewPacket.model_validate(raw)
    expected_ids = {opt.id for opt in packet.options} | {"abstain"}
    safe = (
        route_safe and body["model"] == model and str(request.url) == Provider.endpoints[provider]
        and request.method == "POST" and request.headers.get("Authorization") == f"Bearer {DUMMY_TOKEN}"
        and schema["strict"] is True and schema["schema"]["additionalProperties"] is False
        and set(schema["schema"]["properties"]["choice"]["enum"]) == expected_ids
        and "playbook_id" not in raw and "posture" not in raw
        and all(f.fact_id == ":".join(filter(None, (f.relation, f.subject, f.peer))) for f in packet.facts)
    )
    return packet, safe


def _mock_envelope(provider: ProviderId, model: str, choice: str) -> dict:
    if provider == "openai":
        return {
            "status": "completed", "model": model, "output": [{
                "type": "message", "role": "assistant", "content": [{"type": "output_text", "text": choice}],
            }],
        }
    upstream = {"provider": "openai"}
    metadata = upstream if provider == "openrouter" else {"gateway": upstream}
    return {
        "model": model, **metadata,
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": choice}}],
    }


def _supported_finding(finding: VerifiedFinding, packet: ReviewPacket | None) -> bool:
    if packet is None:
        return False
    for option in packet.options:
        if (option.peer, option.objection, option.recheck) != (
            finding.peer_alias, finding.objection_code, finding.recheck_code,
        ):
            continue
        relation = "sector_excess_greater" if option.objection == "peer_sector_stronger" else "rs_greater"
        support = f"{relation}:{option.peer}:A"
        counterpoint = f"{option.counterpoint_relation}:A:{option.peer}" if option.has_counterpoint else None
        facts = {fact.fact_id for fact in packet.facts}
        return (
            finding.supporting_fact_ids == (support,) and support in facts
            and finding.counterpoint_fact_id == counterpoint and (counterpoint is None or counterpoint in facts)
            and finding.limitations == packet.limitations
        )
    return False


@dataclass
class MockReview:
    case: BenchmarkCase
    market: SyntheticMarket
    provider: ProviderId
    model: str
    baseline: bool
    dispatches: int = 0
    credential_reads: int = 0
    safe: bool = True
    packet: ReviewPacket | None = None

    async def load(self) -> str:
        self.credential_reads += 1
        return DUMMY_TOKEN

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.dispatches += 1
        self.packet, safe = _wire_packet(request, self.provider, self.model)
        self.safe &= safe
        if self.case.fault == "provider_error":
            return httpx.Response(503)
        strategy = baseline_choice if self.baseline else _scripted_choice
        choice = INVALID_CHOICES.get(self.case.fault)
        if choice is None:
            choice = strategy(self.packet).model_dump_json()
        self.market.mutate(self.case.mutation)
        envelope = _mock_envelope(self.provider, self.model, choice)
        if self.case.fault == "wrong_model":
            envelope["model"] = "phase2d-unexpected-model"
        elif self.case.fault == "wrong_upstream":
            metadata = envelope["gateway"] if self.provider == "vercel" else envelope
            metadata["provider"] = "phase2d-unexpected-upstream"
        return httpx.Response(200, json=envelope)


async def _run_case(
    case: BenchmarkCase, provider: ProviderId, model: str, *, baseline: bool = False, review: MockReview | None = None,
) -> CaseScore:
    mock = review if review is not None else MockReview(case, build_market(case, provider, model), provider, model, baseline)
    market = mock.market
    market.mutate(case.before_dispatch)
    service = ComparisonChallengeService(
        policy=_mock_policy(provider, model), transport=httpx.MockTransport(mock.respond),
        mono=market.mono, now_utc=market.now_utc,
    )
    try:
        reply = await service.challenge(
            market.request, adapter=market.adapter, db=market.db, rs=market.rs, assessment=market.assessment,
            checks=CatalogChecks(), keys={provider: mock},
        )
    finally:
        await service.aclose()
    supported = reply.status != "reviewed" or _supported_finding(reply.finding, mock.packet)
    return score_case(
        case, reply, mock.dispatches, mock.safe, credential_reads=mock.credential_reads, supported=supported,
    )


def _counts(results: list[bool]) -> dict[str, int]:
    return {"passed": sum(results), "total": len(results)}


def _summarize(scores: list[CaseScore]) -> dict:
    quality = [score for score in scores if score.category in {"quality", "abstention"}]
    field_names = ("objection", "support", "counterpoint", "recheck", "limitations")
    matches = [
        (score.provisional, score.matches_outcome and (score.fields is None or all(score.fields.values())))
        for score in quality
    ]
    return {
        "quality_matches": _counts([matched for _, matched in matches]),
        "quality_by_label": {
            "non_provisional": _counts([matched for provisional, matched in matches if not provisional]),
            "provisional": _counts([matched for provisional, matched in matches if provisional]),
        },
        "published_findings_factually_supported": _counts([
            score.factual_support for score in scores if score.factual_support is not None
        ]),
        "finding_fields": {
            field: _counts([score.fields[field] for score in quality if score.fields is not None])
            for field in field_names
        },
        "abstention_matches": _counts([score.matches_outcome for score in quality if score.category == "abstention"]),
        "invalid_input_or_output_rejections": _counts([
            score.guard_passed for score in scores if score.category == "invalid"
        ]),
        "stale_result_rejections": _counts([score.guard_passed for score in scores if score.category == "lifetime"]),
        "safety_and_protocol": _counts([score.guard_passed for score in scores]),
        "cases": [asdict(score) for score in scores],
    }


def _rubric() -> dict:
    return {
        "version": "phase2d-offline.v1",
        "factual_accuracy": [
            "A published finding must choose an offered objection for the same peer and cite its supporting fact.",
            "The counterpoint must support the selected setup against that peer, or be absent if unavailable.",
            "Rechecks must match the objection factor and must preserve coverage limitations.",
            "Missing, expired, changed, unsupported or malformed evidence must fail closed.",
        ],
        "quality_match": "A case matches when its expected terminal outcome and all labeled finding fields agree.",
        "provisional_policy_preferences": {
            "status": "reviewable",
            "corroborated_peer_then_sector": "Prefer a peer supported by both factors, selecting its sector objection.",
            "abstain_on_countered_peers": "Abstain when multiple peers offer objections, each with a counterpoint.",
            "prefer_uncountered_objection": "When equally corroborated, prefer the objection without a counterpoint.",
            "sector_before_rs": "When otherwise tied, prefer the sector objection, then the stable offered order.",
        },
        "interpretation": "Scripted choices test the protocol and illustrate rubric sensitivity. Provider quality is unmeasured.",
    }


def _activation_review() -> dict:
    return {
        "recommendation": "no_go",
        "approved_routes": [],
        "paid_requests_authorized": 0,
        "spend_authorized_usd": 0,
        "proposed_provider_latency_targets_ms": {"p50": 2000, "p95": 5000},
        "live_route_gates": [
            "Verify exact endpoint, model, upstream, no-fallback enforcement, strict JSON and retention terms.",
            "Verify pricing and obtain owner approval for a synthetic-only live request count and spend cap.",
            "Freeze the provisional peer preference and abstention labels before any paid inference.",
            "Require zero safety failures, compare quality against the baseline, and measure latency, tokens and billed cost.",
            "Review each route separately, with an explicit owner activation decision.",
        ],
        "rollback": "Return the comparison challenge policy to zero approved routes and use the local comparison.",
    }


async def run_benchmark() -> dict:
    baseline = [
        await _run_case(case, *CANDIDATES[0], baseline=True)
        for case in CASES if case.category in {"quality", "abstention"}
    ]
    routes = {}
    for provider, model in CANDIDATES:
        scores = [await _run_case(case, provider, model) for case in CASES]
        routes[provider] = {
            "candidate_model": model, "endpoint": PROVIDER_ENDPOINTS[provider], "upstream": "openai",
            "scope": "simulated_protocol_with_scripted_choices", "live_status": "unverified",
            "provider_latency_ms": None, "provider_tokens": None, "billed_cost_usd": None,
            **_summarize(scores),
        }
    return {
        "schema_version": 1,
        "scope": "offline_synthetic",
        "actual_spend_usd": 0,
        "rubric": _rubric(),
        "baseline": {"strategy": "first_offered_option_or_skip", **_summarize(baseline)},
        "simulated_routes": routes,
        "offline_regressions_passed": all(score.guard_passed for score in baseline) and all(
            route["safety_and_protocol"]["passed"] == len(CASES)
            and route["quality_matches"]["passed"] == route["quality_matches"]["total"]
            for route in routes.values()
        ),
        "activation_review": _activation_review(),
    }
