"""Unit, provenance, lifetime, race, privacy, and FastAPI end-to-end tests for Phase 2A."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from deps import (
    get_db,
    get_market_assessment,
    get_product_data,
    get_rs_leaders,
    get_sectors,
    get_tws_adapter,
)
from domain.agent_comparison import (
    ResolutionScopeInput,
    build_facts,
    build_limitations,
    build_snapshot,
    comparison_key,
)
from models.agent_comparison import (
    ComparisonSelection,
    RegistryScopeGuard,
    RowEvidenceRecord,
    SectorObservationRecord,
    SectorStripRecord,
    SourceMembership,
    VerifiedPlaybookRecord,
    VerifiedRuleObservation,
)
from models.discovery import Evidence, EvidenceBatch, EvidenceRequest, RowError
from models.market_scanner import BoardRequest, BoardSnapshot, BrokerCandidate, ScannerHygieneFilters
from models.plan_engine import PlaybookSettings
from routers import market_scanner as scanner_router
from routers import sectors as sectors_router
from services.agent_comparison import resolve_comparison, revalidate
from services.comparison_registry import (
    MAX_BOARD_SCOPES,
    MAX_ROW_VERSIONS,
    MAX_SECTOR_VERSIONS,
    ComparisonRegistry,
    RowBatchProvenance,
    RowProvenance,
    extract_scope_guard,
    normalize_filter_scope,
)
from services.discovery_budget import DiscoveryBudget
from services.discovery_evidence import DiscoveryEvidenceService, _rules_revision
from services.market_assessment import MarketAssessmentService
from services.tws_market_scanner import TwsMarketScanner
from tests.test_market_scanner import FakeClock, _make_adapter, _make_item


def _make_verified_bor() -> VerifiedPlaybookRecord:
    return VerifiedPlaybookRecord(
        playbook_id="bor",
        rules=(
            VerifiedRuleObservation(rule="market_posture"),
            VerifiedRuleObservation(rule="above_sma_50", numeric_value=105.0),
            VerifiedRuleObservation(rule="verified_recent_breakout", numeric_value=3.0),
            VerifiedRuleObservation(rule="retest_distance_percent", numeric_value=0.4),
            VerifiedRuleObservation(rule="daily_close_holds_level", numeric_value=105.0),
        ),
    )


def _make_row_record(
    *,
    ref: str,
    conid: int,
    symbol: str,
    sector_etf: str | None = "XLK",
    rs: float | None = 97.0,
    now: datetime,
    mono: float = 100.0,
    scan_session: str = "2026-12-13",
    daily_as_of: str = "2026-12-11",
    assessment_session: str = "2026-12-11",
    posture: str = "selective",
    rules_rev: str = "rev1",
    leader_rev: str | None = "rs-rev-1",
    playbooks: tuple[VerifiedPlaybookRecord, ...] | None = None,
    sources: SourceMembership | None = None,
    intraday_as_of: str | None = None,
    orb_valid_utc: datetime | None = None,
) -> RowEvidenceRecord:
    return RowEvidenceRecord(
        evidence_ref=ref,
        connection_id="conn-1",
        generation=0,
        conid=conid,
        symbol=symbol,
        sector_etf=sector_etf,
        sector_source="ibkr" if sector_etf else None,
        rs_percentile=rs,
        filter_state="verified",
        filter_scope=normalize_filter_scope(ScannerHygieneFilters()),
        snapshot_id="snap-1",
        sources=sources or SourceMembership(broker=True, leaders=True, watchlists=False),
        scan_session=scan_session,
        daily_as_of=daily_as_of,
        intraday_as_of=intraday_as_of,
        posture=posture,  # type: ignore[arg-type]
        assessment_session=assessment_session,
        rules_revision=rules_rev,
        leader_revision=leader_rev,
        verified_playbooks=playbooks if playbooks is not None else (_make_verified_bor(),),
        valid_until_utc=now + timedelta(seconds=60),
        valid_until_mono=mono + 60.0,
        orb_spread_valid_until_utc=orb_valid_utc,
        orb_spread_valid_until_mono=(mono + 5.0) if orb_valid_utc else None,
        content_digest=f"digest-{conid}-{ref}",
        sequence=1,
    )


def _make_strip(
    *, ref: str, now: datetime, mono: float = 100.0, session_date: str = "2026-12-11",
    values: dict[str, float | None] | None = None,
) -> SectorStripRecord:
    vals = values if values is not None else {"XLK": 1.4, "XLI": 3.2, "XLF": 0.0, "XLE": -2.5, "XLU": -0.5}
    obs = tuple(
        SectorObservationRecord(
            symbol=sym, rs_1w=val, session_date=session_date if val is not None else None,
            coverage="available" if val is not None else "missing",
        )
        for sym, val in sorted(vals.items())
    )
    return SectorStripRecord(
        sector_ref=ref, connection_id="conn-1", generation=0, session_date=session_date,
        observations=obs, valid_until_utc=now + timedelta(seconds=120),
        valid_until_mono=mono + 120.0, content_digest="strip-digest", sequence=1,
    )


def _bor_analysis(
    *, conid: int = 101, posture: str = "selective", rs: float | None = 97.0,
    also_lpb: bool = False, catalyst_text: str = "SECRET_CATALYST_DO_NOT_LEAK",
) -> dict:
    playbooks = [
        {
            "id": "bor",
            "match": True,
            "rules": [
                {"rule": "market_posture", "value": posture, "required": ["healthy", "selective"], "pass": True, "coverage": "known"},
                {"rule": "above_sma_50", "value": 105.0, "required": 100.0, "pass": True, "coverage": "known"},
                {"rule": "verified_recent_breakout", "value": 3, "required": 10, "pass": True, "coverage": "known"},
                {"rule": "retest_distance_percent", "value": 0.4, "required": 1.0, "pass": True, "coverage": "known"},
                {"rule": "daily_close_holds_level", "value": 105.0, "required": 104.5, "pass": True, "coverage": "known"},
            ],
        },
    ]
    if also_lpb:
        playbooks.append({
            "id": "lpb",
            "match": True,
            "rules": [
                {"rule": "market_posture", "value": posture, "required": ["healthy", "selective"], "pass": True, "coverage": "known"},
                {"rule": "published_rs", "value": rs, "required": 90, "pass": True, "coverage": "known"},
                {"rule": "above_sma_50", "value": 105.0, "required": 100.0, "pass": True, "coverage": "known"},
                {"rule": "above_sma_200", "value": 105.0, "required": 90.0, "pass": True, "coverage": "known"},
                {"rule": "sma_50_above_200", "value": 100.0, "required": 90.0, "pass": True, "coverage": "known"},
                {"rule": "weekly_ema_zone_percent", "value": 0.5, "required": 2.0, "pass": True, "coverage": "known"},
                {"rule": "close_above_prior_high", "value": 105.0, "required": 104.0, "pass": True, "coverage": "known"},
            ],
        })
    playbooks.append({
        "id": "orb",
        "match": False,
        "rules": [
            {"rule": "news_or_earnings_gap", "value": catalyst_text, "required": True, "pass": False, "coverage": "known"},
        ],
    })
    return {"conid": conid, "playbooks": playbooks}


def test_brief_core_example_facts_role_swap_and_missing_rs():
    now = datetime(2026, 12, 13, 16, 0, tzinfo=timezone.utc)
    ref_a = "ev_" + "a" * 32
    ref_b = "ev_" + "b" * 32
    sec_ref = "sr_" + "s" * 32
    row_a = _make_row_record(ref=ref_a, conid=101, symbol="STKA", sector_etf="XLK", rs=97.0, now=now)
    row_b = _make_row_record(ref=ref_b, conid=202, symbol="STKB", sector_etf="XLI", rs=91.0, now=now)
    strip = _make_strip(ref=sec_ref, now=now)
    scope = ResolutionScopeInput(
        connection_id="conn-1", generation=0, posture="selective", assessment_session="2026-12-11",
        rules_revision="rev1", allowed_postures=("healthy", "selective"), rs_available=True,
        leader_revision="rs-rev-1", rs_ratings=((101, 97.0), (202, 91.0)),
    )

    sel_ab = ComparisonSelection(
        connection_id="conn-1", selected_ref=ref_a, peer_refs=[ref_b],
        sector_ref=sec_ref, source="all", playbook_id="bor",
    )
    snap_ab = build_snapshot(sel_ab, (row_a, row_b), strip, scope, now)
    facts_ab = build_facts(snap_ab)
    assert [f.fact_id for f in facts_ab] == [
        "playbook_verified:A",
        "playbook_verified:B",
        "sector_excess_greater:B:A",
        "rs_greater:A:B",
    ]
    assert build_limitations(snap_ab) == ()

    # Swapping selection swaps roles and changes comparison_key
    sel_ba = ComparisonSelection(
        connection_id="conn-1", selected_ref=ref_b, peer_refs=[ref_a],
        sector_ref=sec_ref, source="all", playbook_id="bor",
    )
    snap_ba = build_snapshot(sel_ba, (row_b, row_a), strip, scope, now)
    facts_ba = build_facts(snap_ba)
    assert [f.fact_id for f in facts_ba] == [
        "playbook_verified:A",
        "playbook_verified:B",
        "sector_excess_greater:A:B",
        "rs_greater:B:A",
    ]
    assert comparison_key(snap_ab) != comparison_key(snap_ba)

    # Missing published RS on B removes rs_greater and records rs_value_missing limitation
    row_b_no_rs = row_b.model_copy(update={"rs_percentile": None})
    scope_no_b_rs = ResolutionScopeInput(
        connection_id="conn-1", generation=0, posture="selective", assessment_session="2026-12-11",
        rules_revision="rev1", allowed_postures=("healthy", "selective"), rs_available=True,
        leader_revision="rs-rev-1", rs_ratings=((101, 97.0),),
    )
    snap_partial = build_snapshot(sel_ab, (row_a, row_b_no_rs), strip, scope_no_b_rs, now)
    assert [f.fact_id for f in build_facts(snap_partial)] == [
        "playbook_verified:A",
        "playbook_verified:B",
        "sector_excess_greater:B:A",
        "rs_unavailable:B",
    ]
    assert [(lim.code, lim.alias) for lim in build_limitations(snap_partial)] == [("rs_value_missing", "B")]


def test_three_rows_equal_zero_negative_and_absent_sector_never_ties():
    now = datetime(2026, 12, 13, 16, 0, tzinfo=timezone.utc)
    refs = ("ev_" + "1" * 32, "ev_" + "2" * 32, "ev_" + "3" * 32)
    sec_ref = "sr_" + "s" * 32
    row_a = _make_row_record(ref=refs[0], conid=1, symbol="A", sector_etf="XLF", rs=88.0, now=now)  # 0.0 pp
    row_b = _make_row_record(ref=refs[1], conid=2, symbol="B", sector_etf="XLF", rs=88.0, now=now)  # 0.0 pp (equal)
    row_c = _make_row_record(ref=refs[2], conid=3, symbol="C", sector_etf="XLE", rs=None, now=now)  # -2.5 pp
    strip = _make_strip(ref=sec_ref, now=now)
    scope = ResolutionScopeInput(
        connection_id="conn-1", generation=0, posture="selective", assessment_session="2026-12-11",
        rules_revision="rev1", allowed_postures=("healthy", "selective"), rs_available=True,
        leader_revision="rs-rev-1", rs_ratings=((1, 88.0), (2, 88.0)),
    )
    sel = ComparisonSelection(
        connection_id="conn-1", selected_ref=refs[0], peer_refs=[refs[1], refs[2]],
        sector_ref=sec_ref, source="all", playbook_id="bor",
    )
    snap = build_snapshot(sel, (row_a, row_b, row_c), strip, scope, now)
    facts = build_facts(snap)
    assert [f.fact_id for f in facts] == [
        "playbook_verified:A",
        "playbook_verified:B",
        "playbook_verified:C",
        "sector_excess_equal:A:B",
        "sector_excess_greater:A:C",
        "sector_excess_greater:B:C",
        "rs_equal:A:B",
        "rs_unavailable:C",
    ]
    # Negative comparison (-0.5 > -2.5) and missing sector never implies tie with 0.0
    row_neg = _make_row_record(ref=refs[0], conid=1, symbol="A", sector_etf="XLU", rs=None, now=now)
    row_miss = _make_row_record(ref=refs[1], conid=2, symbol="B", sector_etf=None, rs=None, now=now)
    sel_neg = ComparisonSelection(
        connection_id="conn-1", selected_ref=refs[0], peer_refs=[refs[1], refs[2]],
        sector_ref=sec_ref, source="all", playbook_id="bor",
    )
    scope_no_rs = ResolutionScopeInput(
        connection_id="conn-1", generation=0, posture="selective", assessment_session="2026-12-11",
        rules_revision="rev1", allowed_postures=("healthy", "selective"), rs_available=False,
    )
    snap_neg = build_snapshot(sel_neg, (row_neg, row_miss, row_c), strip, scope_no_rs, now)
    neg_ids = [f.fact_id for f in build_facts(snap_neg)]
    assert "sector_excess_greater:A:C" in neg_ids
    assert "sector_excess_unavailable:B" in neg_ids
    assert all("equal" not in fid for fid in neg_ids)


def test_selector_strict_validation_rejects_bad_inputs():
    valid_ev_1 = "ev_" + "a" * 32
    valid_ev_2 = "ev_" + "b" * 32
    valid_sr = "sr_" + "c" * 32

    bad_payloads = [
        # Extra field (price / client fingerprint / custom instruction)
        {"connection_id": "conn-1", "selected_ref": valid_ev_1, "peer_refs": [valid_ev_2], "source": "all", "playbook_id": "bor", "price": 100.0},
        # Coercion rejected (int for connection_id)
        {"connection_id": 12345, "selected_ref": valid_ev_1, "peer_refs": [valid_ev_2], "source": "all", "playbook_id": "bor"},
        # Duplicate selected in peers
        {"connection_id": "conn-1", "selected_ref": valid_ev_1, "peer_refs": [valid_ev_1], "source": "all", "playbook_id": "bor"},
        # Duplicate peer_refs
        {"connection_id": "conn-1", "selected_ref": valid_ev_1, "peer_refs": [valid_ev_2, valid_ev_2], "source": "all", "playbook_id": "bor"},
        # Swapped token kinds (sector ref in selected_ref, row ref in sector_ref)
        {"connection_id": "conn-1", "selected_ref": valid_sr, "peer_refs": [valid_ev_2], "source": "all", "playbook_id": "bor"},
        {"connection_id": "conn-1", "selected_ref": valid_ev_1, "peer_refs": [valid_ev_2], "sector_ref": valid_ev_1, "source": "all", "playbook_id": "bor"},
        # Empty peers or >2 peers
        {"connection_id": "conn-1", "selected_ref": valid_ev_1, "peer_refs": [], "source": "all", "playbook_id": "bor"},
        {"connection_id": "conn-1", "selected_ref": valid_ev_1, "peer_refs": [valid_ev_2, "ev_" + "d" * 32, "ev_" + "e" * 32], "source": "all", "playbook_id": "bor"},
        # Malformed ref syntax
        {"connection_id": "conn-1", "selected_ref": "ev_short", "peer_refs": [valid_ev_2], "source": "all", "playbook_id": "bor"},
    ]
    for payload in bad_payloads:
        with pytest.raises(Exception):
            ComparisonSelection.model_validate(payload)


def test_registry_bounds_eviction_races_and_reset():
    clock = FakeClock()
    reg = ComparisonRegistry(now_utc=clock.now_utc, mono=clock.mono)
    scope = RegistryScopeGuard(connection_id="conn-1", account_guard_hash="acct-hash-1")
    rules_rev = _rules_revision(PlaybookSettings())

    # Race: older ticket held while newer ticket publishes -> newer wins
    t_old = reg.begin(scope)
    t_new = reg.begin(scope)
    ev_new = Evidence(
        conid=101, symbol="NVDA", sector_etf="XLK", rs_percentile=95.0,
        analysis=_bor_analysis(), daily_as_of="2026-12-11",
        valid_until=(clock.now_utc() + timedelta(seconds=60)).isoformat(),
        filter_state="verified",
    )
    ev_old = ev_new.model_copy(update={"rs_percentile": 50.0})
    prov = RowBatchProvenance(
        assessment_session="2026-12-11",
        rows_by_conid={101: RowProvenance(sources=SourceMembership(leaders=True))},
    )
    b_new = reg.record_rows(t_new, EvidenceBatch(
        connection_id="conn-1", checked_at=clock.now_utc().isoformat(),
        session_date="2026-12-13", posture="selective", rules_revision=rules_rev,
        leader_revision="rs-1", items=[ev_new], errors=[],
    ), prov)
    b_old = reg.record_rows(t_old, EvidenceBatch(
        connection_id="conn-1", checked_at=clock.now_utc().isoformat(),
        session_date="2026-12-13", posture="selective", rules_revision=rules_rev,
        leader_revision="rs-1", items=[ev_old], errors=[],
    ), prov)
    assert b_new.items[0].evidence_ref is not None
    assert b_old.items[0].evidence_ref is None
    assert reg._rows[b_new.items[0].evidence_ref].rs_percentile == 95.0

    # Force overflow past MAX_ROW_VERSIONS, MAX_SECTOR_VERSIONS, MAX_BOARD_SCOPES
    for i in range(MAX_ROW_VERSIONS + 40):
        t = reg.begin(scope)
        ev = ev_new.model_copy(update={"conid": 1000 + i, "symbol": f"S{i}", "analysis": _bor_analysis(conid=1000 + i)})
        reg.record_rows(t, EvidenceBatch(
            connection_id="conn-1", checked_at=clock.now_utc().isoformat(),
            session_date="2026-12-13", posture="selective", rules_revision=rules_rev,
            leader_revision="rs-1", items=[ev], errors=[],
        ), RowBatchProvenance(assessment_session="2026-12-11", rows_by_conid={1000 + i: RowProvenance(sources=SourceMembership(leaders=True))}))

    for i in range(MAX_SECTOR_VERSIONS + 5):
        t = reg.begin(scope)
        reg.record_sectors(t, [{"symbol": "XLK", "rs_1w": float(i), "session_date": "2026-12-11", "coverage": "available"}])

    for i in range(MAX_BOARD_SCOPES + 10):
        t = reg.begin(scope)
        f = ScannerHygieneFilters(min_price=float(5 + i))
        board = BoardSnapshot(
            connection_id="conn-1", snapshot_id=f"snap-{i}", preset_id="top_gainers",
            source_as_of=clock.now_utc().isoformat(), served_at=clock.now_utc().isoformat(),
            cached=False, state="fresh", rows=[BrokerCandidate(conid=101, symbol="NVDA", provider_rank=1)],
        )
        reg.record_board(t, board, f)

    assert len(reg._rows) <= MAX_ROW_VERSIONS
    assert len(reg._active_row_ref) <= MAX_ROW_VERSIONS
    assert len(reg._row_latest_seq) <= MAX_ROW_VERSIONS
    assert len(reg._sectors) <= MAX_SECTOR_VERSIONS
    assert len(reg._boards) <= MAX_BOARD_SCOPES
    assert len(reg._boards_by_id) <= MAX_BOARD_SCOPES

    # Reset clears every retained index and advances generation
    gen_before = reg.generation
    reg.reset()
    assert reg.generation == gen_before + 1
    assert not reg._rows and not reg._active_row_ref and not reg._row_latest_seq
    assert not reg._sectors and not reg._boards and not reg._boards_by_id and not reg._board_absence_seq


@pytest.mark.asyncio
async def test_end_to_end_fastapi_path_privacy_revalidation_and_account_switch():
    clock = FakeClock()
    now = clock.now_utc()
    items = [_make_item(0, 101, "NVDA", "NVIDIA"), _make_item(1, 202, "MSFT", "Microsoft")]
    adapter, _ = _make_adapter(items, connection_id="conn-e2e")
    acct = {"id": "DU987654"}
    adapter.connected_account_id = lambda: acct["id"]
    adapter._market_scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    adapter._discovery_budget = DiscoveryBudget(mono=clock.mono)

    warm_a = SimpleNamespace(last=142.0, close=140.0, high=144.0, low=139.0, volume=1_000_000.0, ask=142.02, bid=142.00, entry_data_eligible=True, market_data_type="live")
    warm_b = SimpleNamespace(last=410.0, close=405.0, high=415.0, low=403.0, volume=900_000.0, ask=410.02, bid=410.00, entry_data_eligible=True, market_data_type="live")
    adapter._quote_pool = SimpleNamespace(
        get_warm=lambda cid, max_age_sec=5.0: warm_a if cid == 101 else (warm_b if cid == 202 else None),
        get_warm_with_meta=lambda cid, max_age_sec=5.0: (
            (warm_a, clock.now_utc(), False) if cid == 101 else ((warm_b, clock.now_utc(), False) if cid == 202 else (None, None, False))
        ),
        try_discovery_quote=lambda cid, meta, owner: None,
        release_discovery=lambda owner: None,
    )
    adapter._discovery_evidence = DiscoveryEvidenceService(adapter, now_utc=clock.now_utc, mono=clock.mono)

    # Stub assemble_analysis on discovery_evidence module for deterministic matched bor setups
    import services.discovery_evidence as de_mod
    orig_assemble = de_mod.assemble_analysis
    de_mod.assemble_analysis = lambda conid, *_a, **_kw: _bor_analysis(
        conid=conid,
        rs=97.0 if conid == 101 else 91.0,
        catalyst_text="MALICIOUS_PRIVATE_SENTINEL_XYZ",
    )

    from services.plan_analysis import recent_completed_sessions
    from tests.test_discovery import _make_daily_bars
    daily_bars = _make_daily_bars(40, base_close=100.0, volume=200_000.0)
    completed_dates = recent_completed_sessions(now, 40)
    for bar, d in zip(daily_bars, completed_dates):
        bar["t"] = int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp() * 1000)
    last_completed = completed_dates[-1]

    meta_by_conid = {
        101: {"conid": 101, "symbol": "NVDA", "secType": "STK", "sector_etf": "XLK", "sector_etf_source": "ibkr"},
        202: {"conid": 202, "symbol": "MSFT", "secType": "STK", "sector_etf": "XLI", "sector_etf_source": "ibkr"},
    }
    data = SimpleNamespace(
        history=AsyncMock(return_value={"data": daily_bars, "coverage": {"ath_status": "unknown"}}),
        contract_info=AsyncMock(side_effect=lambda cid: meta_by_conid[cid]),
    )
    rs = SimpleNamespace(
        get_snapshot=lambda: SimpleNamespace(
            status="available", source_revision="rs-rev-42",
            items=[
                SimpleNamespace(conid=101, symbol="NVDA", published_percentile=97.0),
                SimpleNamespace(conid=202, symbol="MSFT", published_percentile=91.0),
            ],
        )
    )
    assess_resp = SimpleNamespace(posture="selective", evidence_session=last_completed)
    assessment = SimpleNamespace(
        get_assessment=AsyncMock(return_value=assess_resp),
        peek_current_assessment=lambda: assess_resp,
    )
    settings_box = {"json": PlaybookSettings().model_dump_json()}
    db = SimpleNamespace(
        get_setting=AsyncMock(side_effect=lambda _k: settings_box["json"]),
        local_watchlists=AsyncMock(return_value=[{"id": "wl-1", "name": "MY_PRIVATE_WATCHLIST_NAME"}]),
        local_watchlist_rows=AsyncMock(return_value=[{"conid": 101, "symbol": "NVDA"}]),
    )
    sector_service = SimpleNamespace(
        get_sector_rotation_strip=AsyncMock(return_value=[
            {"symbol": "XLK", "name": "Technology", "conid": 10, "rs_1w": 1.4, "rs_1m": 2.0, "rs_3m": 3.0, "rs_intraday": None, "ret_1w": 2.4, "ret_1m": 3.0, "ret_3m": 4.0, "ret_intraday": None, "session_date": last_completed, "coverage": "available", "source_as_of": now.isoformat()},
            {"symbol": "XLI", "name": "Industrials", "conid": 11, "rs_1w": 3.2, "rs_1m": 1.0, "rs_3m": 2.0, "rs_intraday": None, "ret_1w": 4.2, "ret_1m": 2.0, "ret_3m": 3.0, "ret_intraday": None, "session_date": last_completed, "coverage": "available", "source_as_of": now.isoformat()},
        ])
    )

    app = FastAPI()
    app.include_router(scanner_router.router)
    app.include_router(sectors_router.router)
    app.dependency_overrides[get_tws_adapter] = lambda: adapter
    app.dependency_overrides[get_product_data] = lambda: data
    app.dependency_overrides[get_rs_leaders] = lambda: rs
    app.dependency_overrides[get_market_assessment] = lambda: assessment
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_sectors] = lambda: sector_service

    try:
        client = TestClient(app)
        board_res = client.post("/scanner/board", json={"preset_id": "top_gainers", "filters": {}})
        assert board_res.status_code == 200
        board_json = board_res.json()
        snap_id = board_json["snapshot_id"]

        ev_res = client.post("/scanner/evidence", json={
            "connection_id": "conn-e2e", "snapshot_id": snap_id, "conids": [101, 202],
        })
        assert ev_res.status_code == 200
        ev_items = ev_res.json()["items"]
        ref_a, ref_b = ev_items[0]["evidence_ref"], ev_items[1]["evidence_ref"]
        assert ref_a and ref_a.startswith("ev_") and ref_b and ref_b.startswith("ev_")

        # Cached Evidence in DiscoveryEvidenceService remains free of evidence_ref
        assert all(cached_ev.evidence_ref is None for cached_ev in adapter._discovery_evidence._cache.values())

        strip_res = client.get("/sectors/rotation-strip")
        assert strip_res.status_code == 200
        strip_rows = strip_res.json()
        sector_ref = strip_rows[0]["sector_ref"]
        assert sector_ref and sector_ref.startswith("sr_")
        assert all(r["sector_ref"] == sector_ref for r in strip_rows)

        selection = ComparisonSelection(
            connection_id="conn-e2e", selected_ref=ref_a, peer_refs=[ref_b],
            sector_ref=sector_ref, snapshot_id=snap_id, source="broker", playbook_id="bor",
        )
        result = await resolve_comparison(selection, adapter=adapter, db=db, rs=rs, assessment=assessment)
        assert result.status == "ready"
        assert [f.fact_id for f in result.facts] == [
            "playbook_verified:A", "playbook_verified:B",
            "sector_excess_greater:B:A", "rs_greater:A:B",
        ]
        # Privacy sentinel check on serialized categorical projection
        proj_bytes = result.projection.model_dump_json()
        for forbidden in (
            "MY_PRIVATE_WATCHLIST_NAME", "MALICIOUS_PRIVATE_SENTINEL_XYZ",
            "DU987654", "NVDA", "MSFT", "conn-e2e", ref_a, ref_b, sector_ref,
            "1.4", "3.2", "97", "91", last_completed,
        ):
            assert forbidden not in proj_bytes

        # Revalidate succeeds when unchanged, fails when rules change
        reval_ok = await revalidate(selection, result.comparison_key, adapter=adapter, db=db, rs=rs, assessment=assessment)
        assert reval_ok.status == "ready" and reval_ok.comparison_key == result.comparison_key

        new_settings = PlaybookSettings()
        new_settings.bor.days = 12
        settings_box["json"] = new_settings.model_dump_json()
        reval_changed = await revalidate(selection, result.comparison_key, adapter=adapter, db=db, rs=rs, assessment=assessment)
        assert reval_changed.status == "unavailable" and reval_changed.reason == "incompatible_evidence"

        # Restore settings, test same-connection account switch fails closed
        settings_box["json"] = PlaybookSettings().model_dump_json()
        acct["id"] = "DU000000"
        switched = await resolve_comparison(selection, adapter=adapter, db=db, rs=rs, assessment=assessment)
        assert switched.status == "unavailable" and switched.reason == "evidence_unavailable"
    finally:
        de_mod.assemble_analysis = orig_assemble


def test_market_assessment_peek_is_read_only_and_respects_expiry():
    now = datetime(2026, 12, 11, 17, 0, tzinfo=timezone.utc)
    clock = {"now": now}
    ibkr = SimpleNamespace(history=AsyncMock(), get_conid=AsyncMock())
    svc = MarketAssessmentService(ibkr, now=lambda: clock["now"])
    assert svc.peek_current_assessment() is None
    assert ibkr.history.await_count == 0 and ibkr.get_conid.await_count == 0

    expected, _, _, _ = svc._session_context()
    cached = svc._unavailable(now.isoformat(), "test").model_copy(
        update={"status": "complete", "posture": "healthy", "expected_session": expected.isoformat(), "evidence_session": expected.isoformat()}
    )
    svc._cache[expected.isoformat()] = (now.timestamp() + 60.0, cached)
    hit = svc.peek_current_assessment()
    assert hit is not None and hit.posture == "healthy"
    assert svc._extended_task is None
    assert ibkr.history.await_count == 0

    # After expiry -> None without fetching
    clock["now"] = now + timedelta(seconds=61)
    assert svc.peek_current_assessment() is None
    assert ibkr.history.await_count == 0


@pytest.mark.asyncio
async def test_orb_spread_freshness_board_rotation_removal_and_overlay_flip():
    clock = FakeClock()
    now = clock.now_utc()
    items = [_make_item(0, 101, "NVDA"), _make_item(1, 202, "MSFT")]
    adapter, _ = _make_adapter(items, connection_id="conn-life")
    adapter.connected_account_id = lambda: "DU555555"
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    adapter._market_scanner = scanner
    adapter._discovery_budget = DiscoveryBudget(mono=clock.mono)

    quote_state = {"price_a": 142.0, "obs_a": clock.now_utc()}
    def _mk_q(px):
        return SimpleNamespace(last=px, close=px - 1, high=px * 1.02, low=px * 0.98, volume=1_000_000.0, ask=px + 0.01, bid=px, entry_data_eligible=True, market_data_type="live")

    adapter._quote_pool = SimpleNamespace(
        get_warm=lambda cid, max_age_sec=5.0: _mk_q(quote_state["price_a"] if cid == 101 else 410.0),
        get_warm_with_meta=lambda cid, max_age_sec=5.0: (
            (_mk_q(quote_state["price_a"]), quote_state["obs_a"], False) if cid == 101 else (_mk_q(410.0), clock.now_utc(), False)
        ),
        try_discovery_quote=lambda cid, meta, owner: None,
        release_discovery=lambda owner: None,
    )
    svc = DiscoveryEvidenceService(adapter, now_utc=clock.now_utc, mono=clock.mono)
    adapter._discovery_evidence = svc

    import services.discovery_evidence as de_mod
    orig_assemble = de_mod.assemble_analysis
    de_mod.assemble_analysis = lambda conid, *_a, **_kw: _bor_analysis(conid=conid, rs=97.0 if conid == 101 else 91.0)
    from services.plan_analysis import recent_completed_sessions
    from tests.test_discovery import _make_daily_bars
    daily_bars = _make_daily_bars(40, base_close=100.0, volume=200_000.0)
    completed_dates = recent_completed_sessions(now, 40)
    for bar, d in zip(daily_bars, completed_dates):
        bar["t"] = int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp() * 1000)
    last_completed = completed_dates[-1]

    meta_by_conid = {
        101: {"conid": 101, "symbol": "NVDA", "secType": "STK", "sector_etf": "XLK"},
        202: {"conid": 202, "symbol": "MSFT", "secType": "STK", "sector_etf": "XLI"},
    }
    data = SimpleNamespace(
        history=AsyncMock(return_value={"data": daily_bars, "coverage": {"ath_status": "unknown"}}),
        contract_info=AsyncMock(side_effect=lambda cid: meta_by_conid[cid]),
    )
    rs = SimpleNamespace(get_snapshot=lambda: SimpleNamespace(
        status="available", source_revision="rs-1",
        items=[SimpleNamespace(conid=101, symbol="NVDA", published_percentile=97.0), SimpleNamespace(conid=202, symbol="MSFT", published_percentile=91.0)],
    ))
    assess_resp = SimpleNamespace(posture="selective", evidence_session=last_completed)
    assessment = SimpleNamespace(get_assessment=AsyncMock(return_value=assess_resp), peek_current_assessment=lambda: assess_resp)
    db = SimpleNamespace(get_setting=AsyncMock(return_value=PlaybookSettings().model_dump_json()), local_watchlists=AsyncMock(return_value=[]), local_watchlist_rows=AsyncMock(return_value=[]))

    try:
        # 1. Board 1 + evidence
        t1 = svc.comparisons.begin(extract_scope_guard(adapter))
        b1 = await scanner.board(BoardRequest(preset_id="top_gainers"))
        svc.comparisons.record_board(t1, b1, ScannerHygieneFilters())
        ev1 = await svc.evaluate(EvidenceRequest(connection_id="conn-life", snapshot_id=b1.snapshot_id, conids=[101, 202]), data=data, rs=rs, assessment=assessment, db=db)
        ref_a1, ref_b1 = ev1.items[0].evidence_ref, ev1.items[1].evidence_ref
        assert ref_a1 and ref_b1

        # 2. Harmless snapshot ID rotation after 16s keeps membership without extending row deadline
        clock.advance(16.0)
        quote_state["obs_a"] = clock.now_utc()
        t2 = svc.comparisons.begin(extract_scope_guard(adapter))
        b2 = await scanner.board(BoardRequest(preset_id="top_gainers"))
        assert b2.snapshot_id != b1.snapshot_id
        svc.comparisons.record_board(t2, b2, ScannerHygieneFilters())

        sel_old_snap = ComparisonSelection(connection_id="conn-life", selected_ref=ref_a1, peer_refs=[ref_b1], snapshot_id=b1.snapshot_id, source="broker", playbook_id="bor")
        res_old_snap = await resolve_comparison(sel_old_snap, adapter=adapter, db=db, rs=rs, assessment=assessment)
        assert res_old_snap.status == "unavailable"  # Older board rejected

        sel_rot = ComparisonSelection(connection_id="conn-life", selected_ref=ref_a1, peer_refs=[ref_b1], snapshot_id=b2.snapshot_id, source="broker", playbook_id="bor")
        res_rot = await resolve_comparison(sel_rot, adapter=adapter, db=db, rs=rs, assessment=assessment)
        assert res_rot.status == "ready"  # Harmless rotation allowed

        # 3. Warm-cache overlay flips filter eligibility for 101 (price drops below min_price 5.0)
        quote_state["price_a"] = 2.0
        ev2 = await svc.evaluate(EvidenceRequest(connection_id="conn-life", snapshot_id=b2.snapshot_id, conids=[101]), data=data, rs=rs, assessment=assessment, db=db)
        assert ev2.items[0].filter_state == "filtered"
        ref_a2 = ev2.items[0].evidence_ref
        assert ref_a2 != ref_a1
        # Old ref rejected, new filtered ref rejected under broker source, cache unchanged (no evidence_ref)
        assert (await resolve_comparison(sel_rot, adapter=adapter, db=db, rs=rs, assessment=assessment)).status == "unavailable"
        sel_filt = ComparisonSelection(connection_id="conn-life", selected_ref=ref_a2, peer_refs=[ref_b1], snapshot_id=b2.snapshot_id, source="broker", playbook_id="bor")
        assert (await resolve_comparison(sel_filt, adapter=adapter, db=db, rs=rs, assessment=assessment)).status == "unavailable"
        assert all(c.evidence_ref is None for c in svc._cache.values())
    finally:
        de_mod.assemble_analysis = orig_assemble
