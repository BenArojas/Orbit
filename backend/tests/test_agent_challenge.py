"""Domain, privacy, policy, lifecycle, concurrency, and authenticated route tests for Phase 2B."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from deps import get_db, get_market_assessment, get_rs_leaders, get_tws_adapter
from domain.agent_challenge import (
    ChoiceChangedError,
    PacketBuildContext,
    build_options,
    build_packet,
    validate_choice,
)
from main import app as prod_app
from models.agent_challenge import ChallengeRequest, ExpectedRoute, ModelChoice
from models.agent_comparison import (
    CategoricalProjection,
    ComparisonFact,
    ComparisonLimitation,
    ComparisonReadyResult,
    ComparisonScopeSnapshot,
    ComparisonSelection,
    ComparisonSnapshot,
    SnapshotCandidate,
    SourceMembership,
    VerifiedPlaybookRecord,
    VerifiedRuleObservation,
)
from models.agent_runtime import AgentSettings, CapabilityProfile, ProviderSelection
from models.discovery import Evidence, EvidenceBatch
from models.market_scanner import BoardRequest, ScannerHygieneFilters
from models.plan_engine import PlaybookSettings
from routers import agent_runtime as agent_router
from services.agent_challenge import ComparisonChallengeService
from services.agent_challenge_policy import (
    PRODUCTION_POLICY,
    ChallengePolicy,
    RouteRule,
    authorize,
)
from services.agent_model_catalog import CatalogChecks
from services.agent_privacy import SETTING_KEY
from services.agent_provider import Provider
from services.comparison_registry import (
    RowBatchProvenance,
    RowProvenance,
    extract_scope_guard,
    normalize_filter_scope,
)
from services.discovery_evidence import DiscoveryEvidenceService, _rules_revision
from services.tws_market_scanner import TwsMarketScanner
from sidecar_security import SESSION_HEADER, SidecarSecurityMiddleware
from tests.test_agent_comparison import _bor_analysis
from tests.test_market_scanner import FakeClock, _make_adapter, _make_item

REQ_UUID_1 = "11111111-1111-4111-8111-111111111111"
REQ_UUID_2 = "22222222-2222-4222-8222-222222222222"
REQ_UUID_3 = "33333333-3333-4333-8333-333333333333"


def _synthetic_policy(provider: str, model: str, *, include_playbook=False, include_posture=False) -> ChallengePolicy:
    endpoint = "responses" if provider == "openai" else "chat_completions"
    profile = CapabilityProfile(
        name=f"test.{provider}.{model}.structured_review.v1",
        provider=provider,  # type: ignore[arg-type]
        endpoint=endpoint,  # type: ignore[arg-type]
        model=model,
        task="structured_review",
        schema_version="comparison.v1",
        supports_text=True,
        supports_strict_json=True,
        verified=True,
    )
    return ChallengePolicy(
        enabled=True,
        policy_version="test.sim.v1",
        approved_routes=(
            RouteRule(
                provider=provider,  # type: ignore[arg-type]
                endpoint=endpoint,  # type: ignore[arg-type]
                model=model,
                upstream="openai",
                allow_categorical_facts=True,
                include_playbook=include_playbook,
                include_posture=include_posture,
                require_zero_data_retention=True,
            ),
        ),
        verified_profiles={(provider, endpoint, model, "structured_review", "comparison.v1"): profile},  # type: ignore[dict-item]
    )


def _make_ready_result(
    *,
    facts: tuple[ComparisonFact, ...],
    limitations: tuple[ComparisonLimitation, ...] = (),
    aliases: tuple[str, ...] = ("A", "B"),
    source: str = "watchlists",
) -> ComparisonReadyResult:
    pb = VerifiedPlaybookRecord(playbook_id="bor", rules=(VerifiedRuleObservation(rule="market_posture"),))
    cands = tuple(
        SnapshotCandidate(
            alias=al, conid=100 + i, symbol=f"SECRET_SYM_{al}", sector_etf="XLK",
            sector_excess_1w=1.4 if al == "A" else 3.2, rs_percentile=97.0 if al == "A" else 91.0,
            filter_state="verified", sources=SourceMembership(watchlists=True),
            daily_as_of="2026-12-11", scan_session="2026-12-13", verified_playbook=pb,
        )
        for i, al in enumerate(aliases)
    )
    scope = ComparisonScopeSnapshot(
        connection_id="conn-1", generation=0, source=source, effective_source=source,  # type: ignore[arg-type]
        playbook_id="bor", posture="selective", assessment_session="2026-12-11",
        scan_session="2026-12-13", daily_as_of="2026-12-11", rules_revision="rev1",
        leader_revision="rs-1", rs_available=True, sector_strip_present=True,
        sector_session="2026-12-11", valid_until="2026-12-13T16:05:00+00:00",
    )
    snap = ComparisonSnapshot(scope=scope, candidates=cands)
    proj = CategoricalProjection(
        playbook_id="bor", posture="selective", source=source,  # type: ignore[arg-type]
        candidate_aliases=aliases, facts=facts, limitations=limitations,  # type: ignore[arg-type]
    )
    return ComparisonReadyResult(
        snapshot=snap, comparison_key="cmp:v1:abc", valid_until=scope.valid_until,
        facts=facts, limitations=limitations, projection=proj,
    )


def test_domain_options_role_reversal_ties_three_names_and_option_meaning_change():
    # Worked example: B sector > A, A RS > B
    f_ab = (
        ComparisonFact(fact_id="playbook_verified:A", relation="playbook_verified", subject="A"),
        ComparisonFact(fact_id="playbook_verified:B", relation="playbook_verified", subject="B"),
        ComparisonFact(fact_id="sector_excess_greater:B:A", relation="sector_excess_greater", subject="B", peer="A"),
        ComparisonFact(fact_id="rs_greater:A:B", relation="rs_greater", subject="A", peer="B"),
    )
    ready_ab = _make_ready_result(facts=f_ab)
    opts = build_options(ready_ab)
    assert len(opts) == 1
    assert opts[0].option_id == "O1"
    assert opts[0].objection_code == "peer_sector_stronger"
    assert opts[0].peer_alias == "B"
    assert opts[0].supporting_fact_ids == ("sector_excess_greater:B:A",)
    assert opts[0].counterpoint_fact_id == "rs_greater:A:B"
    assert opts[0].recheck_code == "recheck_next_completed_sector_session"

    # Packet strips source, symbols, values, and omits playbook/posture unless permitted
    pkt_bytes = build_packet(opts, PacketBuildContext(ready=ready_ab)).model_dump_json(exclude_none=True)
    for forbidden in ("watchlists", "SECRET_SYM_A", "SECRET_SYM_B", "1.4", "3.2", "97", "91", "bor", "selective"):
        assert forbidden not in pkt_bytes

    # Role reversal: B selected as A -> peer_rs_stronger with sector counterpoint
    f_rev = (
        ComparisonFact(fact_id="playbook_verified:A", relation="playbook_verified", subject="A"),
        ComparisonFact(fact_id="playbook_verified:B", relation="playbook_verified", subject="B"),
        ComparisonFact(fact_id="sector_excess_greater:A:B", relation="sector_excess_greater", subject="A", peer="B"),
        ComparisonFact(fact_id="rs_greater:B:A", relation="rs_greater", subject="B", peer="A"),
    )
    ready_rev = _make_ready_result(facts=f_rev)
    opts_rev = build_options(ready_rev)
    with pytest.raises(ValueError):
        build_packet(opts_rev, PacketBuildContext(ready=ready_ab))
    with pytest.raises(ValueError):
        build_packet(opts_rev, PacketBuildContext(ready=ready_rev))
    assert len(opts_rev) == 1 and opts_rev[0].objection_code == "peer_rs_stronger"
    assert opts_rev[0].counterpoint_fact_id == "sector_excess_greater:A:B"
    assert opts_rev[0].recheck_code == "recheck_next_published_rs_update"

    # Changed option meaning: old O1 (peer_sector_stronger) cannot validate against new O1 (peer_rs_stronger)
    with pytest.raises(ChoiceChangedError):
        validate_choice(ModelChoice(choice="O1"), opts, ready_rev)

    # Ties & B-vs-C-only facts produce ZERO objections against A
    f_tie_bc = (
        ComparisonFact(fact_id="playbook_verified:A", relation="playbook_verified", subject="A"),
        ComparisonFact(fact_id="playbook_verified:B", relation="playbook_verified", subject="B"),
        ComparisonFact(fact_id="playbook_verified:C", relation="playbook_verified", subject="C"),
        ComparisonFact(fact_id="sector_excess_equal:A:B", relation="sector_excess_equal", subject="A", peer="B"),
        ComparisonFact(fact_id="sector_excess_greater:B:C", relation="sector_excess_greater", subject="B", peer="C"),
        ComparisonFact(fact_id="rs_greater:C:B", relation="rs_greater", subject="C", peer="B"),
    )
    assert build_options(_make_ready_result(facts=f_tie_bc, aliases=("A", "B", "C"))) == ()

    # Missing RS retains limitation and omits counterpoint
    f_no_rs = (
        ComparisonFact(fact_id="playbook_verified:A", relation="playbook_verified", subject="A"),
        ComparisonFact(fact_id="playbook_verified:B", relation="playbook_verified", subject="B"),
        ComparisonFact(fact_id="sector_excess_greater:B:A", relation="sector_excess_greater", subject="B", peer="A"),
        ComparisonFact(fact_id="rs_unavailable:B", relation="rs_unavailable", subject="B"),
    )
    lims = (ComparisonLimitation(code="rs_value_missing", alias="B"),)
    ready_no_rs = _make_ready_result(facts=f_no_rs, limitations=lims)
    opts_no_rs = build_options(ready_no_rs)
    finding = validate_choice(ModelChoice(choice="O1"), opts_no_rs, ready_no_rs)
    assert finding is not None and finding.counterpoint_fact_id is None and finding.limitations == lims
    assert validate_choice(ModelChoice(choice="abstain"), opts_no_rs, ready_no_rs) is None


def test_production_default_wiring_closed_auth_and_sanitized_422(monkeypatch):
    client = TestClient(prod_app)
    headers = {SESSION_HEADER: prod_app.state.session_secret}
    valid_body = {
        "selection": {
            "connection_id": "conn-prod",
            "selected_ref": "ev_" + "a" * 32,
            "peer_refs": ["ev_" + "b" * 32],
            "source": "all",
            "playbook_id": "bor",
        },
        "expected_provider": "openai",
        "expected_model": "gpt-6-luna",
        "request_id": REQ_UUID_1,
    }
    # Missing / wrong desktop secret -> 401
    assert client.post("/agent/comparison/challenge", json=valid_body).status_code == 401
    assert client.post("/agent/comparison/challenge", headers={SESSION_HEADER: "bad"}, json=valid_body).status_code == 401

    # Override dependencies so we prove zero evidence/key/provider calls happen when disabled
    key_read = AsyncMock(side_effect=AssertionError("key read"))
    monkeypatch.setattr(prod_app.state, "agent_keys", {"openai": SimpleNamespace(load=key_read)}, raising=False)
    monkeypatch.setattr(prod_app.state, "agent_comparison_challenge", ComparisonChallengeService(), raising=False)
    prod_app.dependency_overrides[get_tws_adapter] = lambda: SimpleNamespace()
    prod_app.dependency_overrides[get_db] = lambda: SimpleNamespace(get_setting=AsyncMock(side_effect=AssertionError("db read")))
    prod_app.dependency_overrides[get_rs_leaders] = lambda: SimpleNamespace()
    prod_app.dependency_overrides[get_market_assessment] = lambda: SimpleNamespace()
    try:
        resp = client.post("/agent/comparison/challenge", headers=headers, json=valid_body)
        assert resp.status_code == 200
        assert resp.headers.get("cache-control") == "no-store"
        assert resp.json() == {"request_id": REQ_UUID_1, "status": "unavailable", "code": "disabled"}
        key_read.assert_not_awaited()

        # Extra field fails with sanitized 422 without echoing submitted sentinel
        bad_body = {**valid_body, "prompt": "INJECTED_SENTINEL_NEVER_ECHO"}
        r422 = client.post("/agent/comparison/challenge", headers=headers, json=bad_body)
        assert r422.status_code == 422
        assert "INJECTED_SENTINEL_NEVER_ECHO" not in r422.text

        duplicate = '{"expected_provider":"openrouter",' + json.dumps(valid_body)[1:]
        for body in (duplicate, "[" * 1500 + "]" * 1500):
            invalid = client.post("/agent/comparison/challenge", headers=headers, content=body)
            assert invalid.status_code == 422
            assert invalid.headers["Cache-Control"] == "no-store"

        # Oversized body (> 8 KiB) fails with sanitized 422
        r_big = client.post("/agent/comparison/challenge", headers=headers, content=b"{" + b" " * 9000 + b"}")
        assert r_big.status_code == 422
    finally:
        prod_app.dependency_overrides.clear()


async def _setup_real_2a_fixture(clock: FakeClock, *, provider_id: str, model_id: str):
    items = [_make_item(0, 101, "NVDA", "NVIDIA"), _make_item(1, 202, "MSFT", "Microsoft")]
    adapter, _ = _make_adapter(items, connection_id="conn-2b")
    adapter.connected_account_id = lambda: "DU987654"
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    adapter._market_scanner = scanner
    svc = DiscoveryEvidenceService(adapter, now_utc=clock.now_utc, mono=clock.mono)
    adapter._discovery_evidence = svc
    reg = svc.comparisons
    scope = extract_scope_guard(adapter)

    t_b = reg.begin(scope)
    b = await scanner.board(BoardRequest(preset_id="top_gainers"))
    reg.record_board(t_b, b, ScannerHygieneFilters())
    now = clock.now_utc()
    t_r = reg.begin(scope)
    batch = reg.record_rows(
        t_r,
        EvidenceBatch(
            connection_id="conn-2b", snapshot_id=b.snapshot_id, checked_at=now.isoformat(),
            session_date="2026-12-13", posture="selective", rules_revision=_rules_revision(PlaybookSettings()),
            leader_revision="rs-2b",
            items=[
                Evidence(conid=101, symbol="NVDA", sector_etf="XLK", rs_percentile=97.0,
                         analysis=_bor_analysis(rs=97.0, catalyst_text="MALICIOUS_CATALYST_SENTINEL"),
                         daily_as_of="2026-12-11", valid_until=(now + timedelta(seconds=60)).isoformat(),
                         filter_state="verified"),
                Evidence(conid=202, symbol="MSFT", sector_etf="XLI", rs_percentile=91.0,
                         analysis=_bor_analysis(conid=202, rs=91.0, catalyst_text="MALICIOUS_CATALYST_SENTINEL"),
                         daily_as_of="2026-12-11", valid_until=(now + timedelta(seconds=60)).isoformat(),
                         filter_state="verified"),
            ],
            errors=[],
        ),
        RowBatchProvenance(
            assessment_session="2026-12-11",
            rows_by_conid={
                101: RowProvenance(sources=SourceMembership(broker=True, leaders=True, watchlists=True), filter_scope=normalize_filter_scope(ScannerHygieneFilters())),
                202: RowProvenance(sources=SourceMembership(broker=True, leaders=True, watchlists=True), filter_scope=normalize_filter_scope(ScannerHygieneFilters())),
            },
        ),
    )
    t_s = reg.begin(scope)
    srows = reg.record_sectors(t_s, [
        {"symbol": "XLK", "rs_1w": 1.4, "session_date": "2026-12-11", "coverage": "available"},
        {"symbol": "XLI", "rs_1w": 3.2, "session_date": "2026-12-11", "coverage": "available"},
    ])
    rs = SimpleNamespace(get_snapshot=lambda: SimpleNamespace(
        status="available", source_revision="rs-2b",
        items=[
            SimpleNamespace(conid=101, symbol="NVDA", published_percentile=97.0),
            SimpleNamespace(conid=202, symbol="MSFT", published_percentile=91.0),
        ],
    ))
    assess = SimpleNamespace(peek_current_assessment=lambda: SimpleNamespace(posture="selective", evidence_session="2026-12-11"))
    saved_agent = AgentSettings(connection=ProviderSelection(provider=provider_id, model=model_id))  # type: ignore[arg-type]
    settings_store = {
        "orbit.engine.playbooks": PlaybookSettings().model_dump_json(),
        SETTING_KEY: saved_agent.model_dump_json(),
    }
    db = SimpleNamespace(
        get_setting=AsyncMock(side_effect=lambda k: settings_store.get(k)),
        set_setting=AsyncMock(side_effect=lambda k, v: settings_store.__setitem__(k, v)),
        local_watchlists=AsyncMock(return_value=[{"id": "wl-1", "name": "PRIVATE_WATCHLIST_SENTINEL"}]),
        local_watchlist_rows=AsyncMock(return_value=[{"conid": 101, "symbol": "NVDA"}, {"conid": 202, "symbol": "MSFT"}]),
    )
    selection = ComparisonSelection(
        connection_id="conn-2b",
        selected_ref=batch.items[0].evidence_ref,
        peer_refs=[batch.items[1].evidence_ref],
        sector_ref=srows[0]["sector_ref"],
        snapshot_id=b.snapshot_id,
        source="broker",
        playbook_id="bor",
    )
    return adapter, db, rs, assess, selection, settings_store


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider_id,model_id,expected_url,resp_json",
    [
        (
            "openai", "gpt-4.1-mini", "https://api.openai.com/v1/responses",
            {"status": "completed", "model": "gpt-4.1-mini", "output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": '{"choice":"O1"}'}]}]},
        ),
        (
            "openrouter", "openai/gpt-4.1-mini", "https://openrouter.ai/api/v1/chat/completions",
            {"model": "openai/gpt-4.1-mini", "provider": "openai", "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": '{"choice":"O1"}'}}]},
        ),
        (
            "vercel", "openai/gpt-4.1-mini", "https://ai-gateway.vercel.sh/v1/chat/completions",
            {"model": "openai/gpt-4.1-mini", "gateway": {"provider": "openai"}, "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": '{"choice":"O1"}'}}]},
        ),
    ],
)
async def test_three_simulated_providers_end_to_end_through_route_and_2a(
    provider_id, model_id, expected_url, resp_json, caplog,
):
    clock = FakeClock()
    adapter, db, rs, assess, selection, _ = await _setup_real_2a_fixture(clock, provider_id=provider_id, model_id=model_id)
    captured_bytes: list[bytes] = []
    captured_urls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        captured_urls.append(str(req.url))
        captured_bytes.append(req.content)
        return httpx.Response(200, json=resp_json)

    policy = _synthetic_policy(provider_id, model_id)
    transport = httpx.MockTransport(handler)
    challenge_svc = ComparisonChallengeService(
        provider=Provider(transport=transport), policy=policy, transport=transport,
        mono=clock.mono, now_utc=clock.now_utc,
    )
    app = FastAPI()
    app.include_router(agent_router.router)
    app.add_middleware(SidecarSecurityMiddleware, secret="desktop-test-session")
    app.state.agent_comparison_challenge = challenge_svc
    app.state.agent_catalog_checks = CatalogChecks()
    app.state.agent_keys = {
        provider_id: SimpleNamespace(load=AsyncMock(return_value="sk-secret-sentinel-999")),
    }
    app.dependency_overrides[get_tws_adapter] = lambda: adapter
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_rs_leaders] = lambda: rs
    app.dependency_overrides[get_market_assessment] = lambda: assess

    try:
        with caplog.at_level(logging.DEBUG):
            client = TestClient(app)
            assert client.post("/agent/comparison/challenge", json={}).status_code == 401
            assert not captured_urls
            client.headers[SESSION_HEADER] = "desktop-test-session"
            resp = client.post("/agent/comparison/challenge", json={
                "selection": selection.model_dump(mode="json"),
                "expected_provider": provider_id,
                "expected_model": model_id,
                "request_id": REQ_UUID_1,
            })
        assert resp.status_code == 200
        assert resp.headers.get("cache-control") == "no-store"
        body = resp.json()
        assert body["status"] == "reviewed"
        assert body["request_id"] == REQ_UUID_1
        assert body["finding"] == {
            "objection_code": "peer_sector_stronger",
            "selected_alias": "A",
            "peer_alias": "B",
            "supporting_fact_ids": ["sector_excess_greater:B:A"],
            "counterpoint_fact_id": "rs_greater:A:B",
            "recheck_code": "recheck_next_completed_sector_session",
            "limitations": [],
        }
        assert captured_urls == [expected_url]
        outbound = captured_bytes[0].decode("utf-8")
        for sentinel in (
            "NVDA", "MSFT", "DU987654", "PRIVATE_WATCHLIST_SENTINEL", "MALICIOUS_CATALYST_SENTINEL",
            "sk-secret-sentinel-999", "conn-2b", "broker", "watchlists", "1.4", "3.2", "97", "91",
            selection.selected_ref, selection.peer_refs[0],
        ):
            assert sentinel not in outbound
        assert "sk-secret-sentinel-999" not in caplog.text
        assert "DU987654" not in caplog.text
    finally:
        await challenge_svc.aclose()


@pytest.mark.asyncio
async def test_coalescing_latest_replacement_invalidation_and_disconnect_isolation():
    clock = FakeClock()
    adapter, db, rs, assess, selection, _ = await _setup_real_2a_fixture(clock, provider_id="openai", model_id="gpt-4.1-mini")
    gate = asyncio.Event()
    calls = 0

    async def slow_handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await gate.wait()
        return httpx.Response(200, json={
            "status": "completed", "model": "gpt-4.1-mini",
            "output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": '{"choice":"O1"}'}]}],
        })

    policy = _synthetic_policy("openai", "gpt-4.1-mini")
    transport = httpx.MockTransport(slow_handler)
    svc = ComparisonChallengeService(
        provider=Provider(transport=transport), policy=policy, transport=transport,
        mono=clock.mono, now_utc=clock.now_utc,
    )
    checks = CatalogChecks()
    keys = {"openai": SimpleNamespace(load=AsyncMock(return_value="sk-dummy-1"))}

    req1 = ChallengeRequest(selection=selection, expected_provider="openai", expected_model="gpt-4.1-mini", request_id=REQ_UUID_1)
    req2 = ChallengeRequest(selection=selection, expected_provider="openai", expected_model="gpt-4.1-mini", request_id=REQ_UUID_2)

    try:
        # 1. Exact duplicate callers coalesce into ONE HTTP call, each keeping its own request_id
        t1 = asyncio.create_task(svc.challenge(req1, adapter=adapter, db=db, rs=rs, assessment=assess, checks=checks, keys=keys))
        t2 = asyncio.create_task(svc.challenge(req2, adapter=adapter, db=db, rs=rs, assessment=assess, checks=checks, keys=keys))
        await asyncio.sleep(0.05)
        assert calls == 1
        # Cancelling waiter 1 does NOT cancel shared job for waiter 2
        t1.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t1
        gate.set()
        r2 = await t2
        assert r2.status == "reviewed" and r2.request_id == REQ_UUID_2
        assert calls == 1

        # 2. Invalidation mid-flight (settings/key mutation) causes in-flight request to resolve as changed
        gate.clear()
        t3 = asyncio.create_task(svc.challenge(req1, adapter=adapter, db=db, rs=rs, assessment=assess, checks=checks, keys=keys))
        await asyncio.sleep(0.05)
        svc.invalidate()
        r3 = await t3
        assert r3.status == "changed" and r3.request_id == REQ_UUID_1
    finally:
        await svc.aclose()


def test_policy_denials_for_production_unverified_unknown_and_corrupt_settings():
    checks = CatalogChecks()
    s = AgentSettings(connection=ProviderSelection(provider="openai", model="gpt-4.1-mini"))
    exp = ExpectedRoute(provider="openai", model="gpt-4.1-mini")
    # Production policy is always disabled
    assert authorize(s, exp, checks, PRODUCTION_POLICY).denial_code == "disabled"
    # Corrupt settings (None) fail closed
    pol = _synthetic_policy("openai", "gpt-4.1-mini")
    assert authorize(None, exp, checks, pol).denial_code == "unsupported_route"
    # Mismatched expected model -> changed
    assert authorize(s, ExpectedRoute(provider="openai", model="gpt-6-luna"), checks, pol).denial_code == "changed"
    # Unavailable / retired model (e.g. gpt-5 retired 2026-12-11) fails closed even with synthetic profile
    s_ret = AgentSettings(connection=ProviderSelection(provider="openai", model="gpt-5"))
    pol_ret = _synthetic_policy("openai", "gpt-5")
    assert authorize(s_ret, ExpectedRoute(provider="openai", model="gpt-5"), checks, pol_ret).denial_code == "unsupported_route"
    # Production CAPABILITY_PROFILES (verified=False) cannot be authorized even if policy.enabled=True
    unverified_pol = pol.model_copy(update={"verified_profiles": None})
    assert authorize(s, exp, checks, unverified_pol).denial_code == "unsupported_route"


async def _challenge_fixture(handler, **options):
    clock = FakeClock()
    model = "gpt-4.1-mini"
    adapter, db, rs, assess, selection, _ = await _setup_real_2a_fixture(
        clock, provider_id="openai", model_id=model,
    )
    svc = ComparisonChallengeService(
        policy=_synthetic_policy("openai", model), transport=httpx.MockTransport(handler),
        mono=clock.mono, now_utc=clock.now_utc, **options,
    )
    req = ChallengeRequest(
        selection=selection, expected_provider="openai", expected_model=model, request_id=REQ_UUID_1,
    )
    deps = dict(adapter=adapter, db=db, rs=rs, assessment=assess, checks=CatalogChecks(),
                keys={"openai": SimpleNamespace(load=AsyncMock(return_value="dummy"))})
    return svc, req, deps, clock


def _success(choice="O1"):
    return httpx.Response(200, json={
        "status": "completed", "model": "gpt-4.1-mini",
        "output": [{"type": "message", "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps({"choice": choice})}]}],
    })


@pytest.mark.asyncio
async def test_deadline_includes_initial_settings_read():
    svc, req, deps, _ = await _challenge_fixture(lambda _: _success(), total_timeout_sec=0.02)
    async def blocked(*_):
        await asyncio.Event().wait()
    deps["db"].get_setting.side_effect = blocked
    try:
        result = await asyncio.wait_for(svc.challenge(req, **deps), timeout=0.3)
        assert result.code == "timeout"
        deps["keys"]["openai"].load.assert_not_awaited()
    finally:
        await svc.aclose()


@pytest.mark.asyncio
async def test_clock_expiry_during_provider_wait_cannot_publish():
    async def late(_):
        clock.advance(7)
        return _success()
    svc, req, deps, clock = await _challenge_fixture(late)
    try:
        result = await svc.challenge(req, **deps)
        assert result.status == "unavailable" and result.code == "timeout"
    finally:
        await svc.aclose()


@pytest.mark.asyncio
async def test_model_change_in_progress_blocks_dispatch():
    svc, req, deps, _ = await _challenge_fixture(lambda _: _success())
    try:
        with svc.route_change():
            result = await svc.challenge(req, **deps)
        assert result.status == "changed"
        deps["keys"]["openai"].load.assert_not_awaited()
        assert (await svc.challenge(req, **deps)).status == "reviewed"
    finally:
        await svc.aclose()


@pytest.mark.asyncio
async def test_gateway_generation_changes_while_final_evidence_is_loading(monkeypatch):
    import services.agent_challenge as module
    original = module.revalidate
    svc, req, deps, _ = await _challenge_fixture(lambda _: _success())
    count = 0

    async def rotating(*args, **kwargs):
        nonlocal count
        result = await original(*args, **kwargs)
        count += 1
        if count == 3:
            deps["checks"].invalidate("openai")
        return result

    monkeypatch.setattr(module, "revalidate", rotating)
    try:
        result = await svc.challenge(req, **deps)
        assert result.status == "changed"
    finally:
        await svc.aclose()


@pytest.mark.asyncio
async def test_late_selection_cannot_publish_and_next_request_uses_its_own_roles():
    started = asyncio.Event()
    calls = 0

    async def handler(_):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await asyncio.Event().wait()
        return _success()

    svc, req, deps, _ = await _challenge_fixture(handler)
    sel = req.selection
    reversed_roles = sel.model_copy(update={"selected_ref": sel.peer_refs[0], "peer_refs": (sel.selected_ref,)})
    newer = req.model_copy(update={"request_id": REQ_UUID_2, "selection": reversed_roles})
    try:
        first = asyncio.create_task(svc.challenge(req, **deps))
        await asyncio.wait_for(started.wait(), 1)
        second = await asyncio.wait_for(svc.challenge(newer, **deps), 1)
        assert (await first).status == "changed"
        assert second.status == "reviewed" and second.request_id == REQ_UUID_2
        assert second.finding.objection_code == "peer_rs_stronger"
        assert calls == 2
    finally:
        await svc.aclose()


@pytest.mark.asyncio
async def test_no_supported_objection_skips_model_and_credential():
    svc, req, deps, _ = await _challenge_fixture(lambda _: pytest.fail("unexpected call"))
    selection = req.selection.model_copy(update={"sector_ref": None})
    try:
        result = await svc.challenge(req.model_copy(update={"selection": selection}), **deps)
        assert result.status == "abstained" and result.reason == "no_supported_objection"
        deps["keys"]["openai"].load.assert_not_awaited()
    finally:
        await svc.aclose()


@pytest.mark.asyncio
async def test_reset_while_answer_waits_discards_reply():
    async def handler(_):
        deps["adapter"]._discovery_evidence.reset()
        return _success()
    svc, req, deps, _ = await _challenge_fixture(handler)
    try:
        assert (await svc.challenge(req, **deps)).status == "changed"
    finally:
        await svc.aclose()


@pytest.mark.asyncio
async def test_abandoning_last_waiter_releases_slot():
    started, cancelled = asyncio.Event(), asyncio.Event()
    async def handler(_):
        if not started.is_set():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        return _success("abstain")

    svc, req, deps, _ = await _challenge_fixture(handler)
    try:
        caller = asyncio.create_task(svc.challenge(req, **deps))
        await asyncio.wait_for(started.wait(), 1)
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        await asyncio.wait_for(cancelled.wait(), 1)
        reply = await asyncio.wait_for(svc.challenge(req, **deps), 1)
        assert reply.status == "abstained" and reply.reason == "model_abstained"
    finally:
        await svc.aclose()
    assert svc._active is None and svc._pending is None and svc._client is None
