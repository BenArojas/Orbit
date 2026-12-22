from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from models.agent_comparison import ComparisonSelection, RegistryScopeGuard, SourceMembership
from models.discovery import Evidence, EvidenceBatch, RowError
from models.market_scanner import BoardRequest, BoardSnapshot, BrokerCandidate, ScannerHygieneFilters
from models.plan_engine import PlaybookSettings
from services.agent_comparison import resolve_comparison
from services.comparison_registry import (
    ComparisonRegistry, RowBatchProvenance, RowProvenance, extract_scope_guard,
    extract_verified_playbooks, normalize_filter_scope,
)
from services.discovery_budget import DiscoveryBudget
from services.discovery_evidence import DiscoveryEvidenceService, _rules_revision
from services.tws_market_scanner import TwsMarketScanner
from tests.test_agent_comparison import _bor_analysis
from tests.test_market_scanner import FakeClock, FakeScanList, _make_adapter, _make_item


@pytest.mark.asyncio
async def test_orb_spread_5s_cap_board_removal_reentry_and_sector_120s_no_slide():
    clock = FakeClock()
    now = clock.now_utc()
    items = [_make_item(0, 101, "NVDA"), _make_item(1, 202, "MSFT")]
    current_items = {"rows": list(items)}
    adapter, _ = _make_adapter(
        [], connection_id="conn-orb",
        req_side_effect=lambda *_a, **_kw: FakeScanList(current_items["rows"]),
    )
    adapter.connected_account_id = lambda: "DU777777"
    scanner = TwsMarketScanner(adapter, mono=clock.mono, now_utc=clock.now_utc, sleep_fn=clock.sleep)
    adapter._market_scanner = scanner
    adapter._discovery_budget = DiscoveryBudget(mono=clock.mono)

    def _mk_q(px):
        return SimpleNamespace(
            last=px, close=px - 1, high=px * 1.02, low=px * 0.98, volume=1_000_000.0,
            ask=px + 0.01, bid=px, entry_data_eligible=True, market_data_type="live",
        )

    adapter._quote_pool = SimpleNamespace(
        get_warm=lambda cid, max_age_sec=5.0: _mk_q(142.0 if cid == 101 else 410.0),
        get_warm_with_meta=lambda cid, max_age_sec=5.0: (_mk_q(142.0 if cid == 101 else 410.0), clock.now_utc(), False),
        try_discovery_quote=lambda cid, meta, owner: None,
        release_discovery=lambda owner: None,
    )
    svc = DiscoveryEvidenceService(adapter, now_utc=clock.now_utc, mono=clock.mono)
    adapter._discovery_evidence = svc

    reg = svc.comparisons
    scope = extract_scope_guard(adapter)
    assert scope is not None

    # 1. Sector strip 120s lifetime: repeated identical reads do NOT slide expiry
    t_s1 = reg.begin(scope)
    strip_payload = [
        {"symbol": "XLK", "rs_1w": 1.4, "session_date": "2026-12-11", "coverage": "available", "source_as_of": clock.now_utc().isoformat()},
        {"symbol": "XLI", "rs_1w": 3.2, "session_date": "2026-12-11", "coverage": "available", "source_as_of": clock.now_utc().isoformat()},
    ]
    out1 = reg.record_sectors(t_s1, strip_payload)
    sref = out1[0]["sector_ref"]
    assert sref is not None
    orig_deadline = reg._sectors[sref].valid_until_utc

    clock.advance(50.0)
    t_s2 = reg.begin(scope)
    strip_payload2 = [{**r, "source_as_of": clock.now_utc().isoformat()} for r in strip_payload]
    out2 = reg.record_sectors(t_s2, strip_payload2)
    assert out2[0]["sector_ref"] == sref
    assert reg._sectors[sref].valid_until_utc == orig_deadline  # Not slid!

    clock.advance(71.0)  # Total 121s > 120s
    assert reg._lookup_sector(sref, clock.now_utc(), clock.mono()) is None

    # 2. ORB spread freshness: valid at t+3s, refused at t+6s while daily is still valid (60s)
    t_orb = reg.begin(scope)
    orb_pb = {
        "id": "orb", "match": True,
        "rules": [
            {"rule": "market_posture", "value": "selective", "required": ["healthy", "selective"], "pass": True, "coverage": "known"},
            {"rule": "news_or_earnings_gap", "value": "earnings beat", "required": True, "pass": True, "coverage": "known"},
            {"rule": "opening_high_set", "value": 100.0, "required": 15, "pass": True, "coverage": "known"},
            {"rule": "close_above_opening_high", "value": 102.0, "required": 100.0, "pass": True, "coverage": "known"},
            {"rule": "above_session_vwap", "value": 102.0, "required": 101.0, "pass": True, "coverage": "known"},
            {"rule": "spread_cents", "value": 1.0, "required": 3.0, "pass": True, "coverage": "known"},
        ],
    }
    rules_rev = _rules_revision(PlaybookSettings())
    orb_now = clock.now_utc()
    orb_mono = clock.mono()
    ev_a = Evidence(
        conid=101, symbol="NVDA", sector_etf="XLK", rs_percentile=97.0,
        analysis={"conid": 101, "playbooks": [orb_pb]}, daily_as_of="2026-12-11",
        intraday_as_of="2026-12-13T14:45:00+00:00",
        valid_until=(orb_now + timedelta(seconds=60)).isoformat(), filter_state="verified",
    )
    ev_b = ev_a.model_copy(update={"conid": 202, "analysis": {"conid": 202, "playbooks": [orb_pb]}, "symbol": "MSFT", "sector_etf": "XLI", "rs_percentile": 91.0})
    orb_batch = reg.record_rows(
        t_orb,
        EvidenceBatch(
            connection_id="conn-orb", checked_at=orb_now.isoformat(), session_date="2026-12-13",
            posture="selective", rules_revision=rules_rev, leader_revision="rs-1",
            items=[ev_a, ev_b], errors=[],
        ),
        RowBatchProvenance(
            assessment_session="2026-12-11",
            rows_by_conid={
                101: RowProvenance(sources=SourceMembership(leaders=True), orb_spread_valid_until_utc=orb_now + timedelta(seconds=5), orb_spread_valid_until_mono=orb_mono + 5.0),
                202: RowProvenance(sources=SourceMembership(leaders=True), orb_spread_valid_until_utc=orb_now + timedelta(seconds=5), orb_spread_valid_until_mono=orb_mono + 5.0),
            },
        ),
    )
    rs_ok = SimpleNamespace(get_snapshot=lambda: SimpleNamespace(
        status="available", source_revision="rs-1",
        items=[SimpleNamespace(conid=101, symbol="NVDA", published_percentile=97.0), SimpleNamespace(conid=202, symbol="MSFT", published_percentile=91.0)],
    ))
    assess_ok = SimpleNamespace(peek_current_assessment=lambda: SimpleNamespace(posture="selective", evidence_session="2026-12-11"))
    db_ok = SimpleNamespace(get_setting=AsyncMock(return_value=PlaybookSettings().model_dump_json()), local_watchlists=AsyncMock(return_value=[]), local_watchlist_rows=AsyncMock(return_value=[]))
    sel_orb = ComparisonSelection(
        connection_id="conn-orb", selected_ref=orb_batch.items[0].evidence_ref,
        peer_refs=[orb_batch.items[1].evidence_ref], source="leaders", playbook_id="orb",
    )
    clock.advance(3.0)
    r_orb_ok = await resolve_comparison(sel_orb, adapter=adapter, db=db_ok, rs=rs_ok, assessment=assess_ok)
    assert r_orb_ok.status == "ready"

    clock.advance(3.0)  # Now 6s elapsed > 5s ORB spread cap (daily 60s still valid!)
    r_orb_expired = await resolve_comparison(sel_orb, adapter=adapter, db=db_ok, rs=rs_ok, assessment=assess_ok)
    assert r_orb_expired.status == "unavailable" and r_orb_expired.reason == "evidence_unavailable"

    # 3. Board removal followed by re-entry requires fresh evidence for broker scope
    t_b1 = reg.begin(scope)
    b1 = await scanner.board(BoardRequest(preset_id="top_gainers"))
    reg.record_board(t_b1, b1, ScannerHygieneFilters())
    t_r1 = reg.begin(scope)
    row_now = clock.now_utc()
    b_ev = reg.record_rows(
        t_r1,
        EvidenceBatch(
            connection_id="conn-orb", snapshot_id=b1.snapshot_id, checked_at=row_now.isoformat(),
            session_date="2026-12-13", posture="selective", rules_revision=rules_rev, leader_revision="rs-1",
            items=[
                Evidence(conid=101, symbol="NVDA", sector_etf="XLK", rs_percentile=97.0, analysis=_bor_analysis(), daily_as_of="2026-12-11", valid_until=(row_now + timedelta(seconds=60)).isoformat(), filter_state="verified"),
                Evidence(conid=202, symbol="MSFT", sector_etf="XLI", rs_percentile=91.0, analysis=_bor_analysis(conid=202), daily_as_of="2026-12-11", valid_until=(row_now + timedelta(seconds=60)).isoformat(), filter_state="verified"),
            ],
            errors=[],
        ),
        RowBatchProvenance(
            assessment_session="2026-12-11",
            rows_by_conid={
                101: RowProvenance(sources=SourceMembership(broker=True), filter_scope=normalize_filter_scope(ScannerHygieneFilters())),
                202: RowProvenance(sources=SourceMembership(broker=True), filter_scope=normalize_filter_scope(ScannerHygieneFilters())),
            },
        ),
    )
    # Remove 101 in board 2
    clock.advance(16.0)
    current_items["rows"] = [items[1]]
    t_b2 = reg.begin(scope)
    b2 = await scanner.board(BoardRequest(preset_id="top_gainers"))
    reg.record_board(t_b2, b2, ScannerHygieneFilters())
    # Re-add 101 in board 3
    clock.advance(16.0)
    current_items["rows"] = list(items)
    t_b3 = reg.begin(scope)
    b3 = await scanner.board(BoardRequest(preset_id="top_gainers"))
    reg.record_board(t_b3, b3, ScannerHygieneFilters())

    sel_reentry = ComparisonSelection(
        connection_id="conn-orb", selected_ref=b_ev.items[0].evidence_ref,
        peer_refs=[b_ev.items[1].evidence_ref], snapshot_id=b3.snapshot_id, source="broker", playbook_id="bor",
    )
    r_reentry = await resolve_comparison(sel_reentry, adapter=adapter, db=db_ok, rs=rs_ok, assessment=assess_ok)
    assert r_reentry.status == "unavailable"  # Must re-evaluate after removal

    # 4. Row error supersedes affected conid without harming unrelated row
    t_err = reg.begin(scope)
    reg.record_rows(
        t_err,
        EvidenceBatch(
            connection_id="conn-orb", checked_at=clock.now_utc().isoformat(), session_date="2026-12-13",
            posture="selective", rules_revision=rules_rev, leader_revision="rs-1",
            items=[], errors=[RowError(conid=101, code="evaluation_unavailable")],
        ),
        RowBatchProvenance(assessment_session="2026-12-11"),
    )
    assert 101 not in reg._active_row_ref
    assert 202 in reg._active_row_ref

    # 5. Missing account identity withholds comparison support cleanly
    adapter.connected_account_id = lambda: None
    assert extract_scope_guard(adapter) is None
    assert (await resolve_comparison(sel_reentry, adapter=adapter, db=db_ok, rs=rs_ok, assessment=assess_ok)).status == "unavailable"


def test_retest_requires_complete_rules_and_captures_the_verified_level():
    original = _bor_analysis()
    modified = _bor_analysis()
    modified["playbooks"][0]["rules"][-1]["required"] = 104.9
    assert extract_verified_playbooks(original) != extract_verified_playbooks(modified)
    for key in ("value", "required"):
        broken = _bor_analysis()
        broken["playbooks"][0]["rules"][-1][key] = None
        assert not extract_verified_playbooks(broken)
    original["playbooks"][0]["rules"].pop()
    assert not extract_verified_playbooks(original)


def test_spread_deadline_uses_book_timestamp_instead_of_last_trade():
    clock = FakeClock()
    svc = DiscoveryEvidenceService(None, now_utc=clock.now_utc, mono=clock.mono)
    now = clock.now_utc()
    quote = SimpleNamespace(
        bid=101, ask=101.02, entry_data_eligible=True, market_data_type="live",
        received_at=now - timedelta(seconds=4),
    )
    assert svc._orb_spread_deadlines(quote, now, now) == (now + timedelta(seconds=1), clock.mono() + 1)
    for observed in (None, now - timedelta(seconds=5), now + timedelta(seconds=1)):
        quote.received_at = observed
        assert svc._orb_spread_deadlines(quote, now, now) == (None, None)


def test_empty_strip_retires_previous_ref_and_supersedes_slower_success():
    clock = FakeClock()
    reg = ComparisonRegistry(now_utc=clock.now_utc, mono=clock.mono)
    guard = RegistryScopeGuard(connection_id="test", account_guard_hash="test-scope")
    rows = [dict(symbol="XLK", coverage="available", rs_1w=1.0, session_date="2026-12-11")]
    token = reg.record_sectors(reg.begin(guard), rows)[0]["sector_ref"]
    delayed = reg.begin(guard)
    assert reg.record_sectors(reg.begin(guard), []) == []
    assert reg._lookup_sector(token, clock.now_utc(), clock.mono()) is None
    assert reg.record_sectors(delayed, rows)[0]["sector_ref"] is None


@pytest.fixture
def comparison_market():
    clock = FakeClock()
    now = clock.now_utc()
    adapter = SimpleNamespace(_connection_id="conn-review", is_connected=lambda: True, connected_account_id=lambda: "DUtest")
    adapter._discovery_evidence = DiscoveryEvidenceService(adapter, now_utc=clock.now_utc, mono=clock.mono)
    registry = adapter._discovery_evidence.comparisons
    guard = extract_scope_guard(adapter)
    filters = ScannerHygieneFilters()
    stocks = [BrokerCandidate(conid=i, symbol=f"S{i}", provider_rank=i) for i in (1, 2)]
    board = BoardSnapshot(
        connection_id="conn-review", snapshot_id="b1", preset_id="top_gainers",
        source_as_of=now.isoformat(), served_at=now.isoformat(), state="fresh", cached=False, rows=stocks,
    )
    registry.record_board(registry.begin(guard), board, filters)
    items = [
        Evidence(conid=i, symbol=f"S{i}", analysis={**_bor_analysis(), "conid": i}, rs_percentile=98-i,
                 daily_as_of="2026-12-11", valid_until=(now+timedelta(seconds=60)).isoformat(),
                 filter_state="verified") for i in (1, 2)
    ]
    batch = EvidenceBatch(
        connection_id="conn-review", snapshot_id="b1", checked_at=now.isoformat(), session_date="2026-12-13",
        posture="selective", rules_revision=_rules_revision(PlaybookSettings()), leader_revision="r", items=items,
    )
    sources = SourceMembership(broker=True, watchlists=True)
    row = RowProvenance(sources=sources, filter_scope=normalize_filter_scope(filters))
    prov = RowBatchProvenance(assessment_session="2026-12-11", rows_by_conid={1: row, 2: row})
    a, b = registry.record_rows(registry.begin(guard), batch, prov).items
    sel = ComparisonSelection(connection_id="conn-review", snapshot_id="b1", source="broker",
                              playbook_id="bor", selected_ref=a.evidence_ref, peer_refs=[b.evidence_ref])
    return SimpleNamespace(adapter=adapter, reg=registry, guard=guard, filters=filters, board=board,
                           sel=sel, batch=batch, prov=prov, clock=clock)


def test_rotation_requires_same_preset_and_actual_membership(comparison_market):
    m = comparison_market
    assert m.reg.resolve(m.sel, m.guard).ok
    other = m.board.model_copy(update={"snapshot_id": "b2", "preset_id": "unusual_volume"})
    m.reg.record_board(m.reg.begin(m.guard), other, m.filters)
    assert not m.reg.resolve(m.sel.model_copy(update={"snapshot_id": "b2"}), m.guard).ok
    assert m.reg.resolve(m.sel, m.guard).ok


def _sources(m):
    db = SimpleNamespace(get_setting=AsyncMock(return_value=None), local_watchlists=AsyncMock(return_value=[]),
                         local_watchlist_rows=AsyncMock(return_value=[{"conid": 1}, {"conid": 2}]))
    rs = SimpleNamespace(get_snapshot=lambda: SimpleNamespace(
        status="available", source_revision="r", items=[
            SimpleNamespace(conid=i, published_percentile=98-i) for i in (1, 2)
        ],
    ))
    assessment = SimpleNamespace(peek_current_assessment=lambda: SimpleNamespace(
        posture="selective", evidence_session="2026-12-11",
    ))
    return dict(adapter=m.adapter, db=db, rs=rs, assessment=assessment)


@pytest.mark.asyncio
async def test_all_sources_require_current_watchlist_after_broker_removal(comparison_market):
    m = comparison_market
    deps = _sources(m)
    empty = m.board.model_copy(update={"snapshot_id": "b3", "rows": []})
    m.reg.record_board(m.reg.begin(m.guard), empty, m.filters)
    sel = m.sel.model_copy(update={"source": "all", "snapshot_id": "b3"})
    assert (await resolve_comparison(sel, **deps)).status == "unavailable"
    deps["db"].local_watchlists.return_value = [{"id": 1}]
    assert (await resolve_comparison(sel, **deps)).status == "ready"


@pytest.mark.asyncio
async def test_old_refs_do_not_revive_after_account_round_trip(comparison_market):
    m = comparison_market
    deps = _sources(m)
    assert (await resolve_comparison(m.sel, **deps)).status == "ready"
    m.adapter.connected_account_id = lambda: "DUother"
    assert (await resolve_comparison(m.sel, **deps)).status == "unavailable"
    m.adapter.connected_account_id = lambda: "DUtest"
    assert (await resolve_comparison(m.sel, **deps)).status == "unavailable"



def test_unrelated_contract_analysis_and_future_publications_are_rejected(comparison_market):
    m = comparison_market
    bad = m.batch.items[0].model_copy(update={"analysis": _bor_analysis(conid=2)})
    mixed = m.batch.model_copy(update={"items": [bad, m.batch.items[1]]})
    publication = m.reg.record_rows(m.reg.begin(m.guard), mixed, m.prov)
    assert publication.items[0].evidence_ref is None
    assert publication.items[1].evidence_ref
    future = (m.clock.now_utc() + timedelta(seconds=3)).isoformat()
    late = m.reg.record_rows(m.reg.begin(m.guard), m.batch.model_copy(update={"checked_at": future}), m.prov)
    assert all(row.evidence_ref is None for row in late.items)


def test_monotonic_orb_deadline_survives_wall_clock_rollback(comparison_market):
    m = comparison_market
    row = RowProvenance(
        sources=SourceMembership(broker=True), filter_scope=normalize_filter_scope(m.filters),
        orb_spread_valid_until_utc=m.clock.now_utc() + timedelta(seconds=5),
        orb_spread_valid_until_mono=m.clock.mono() + 5,
    )
    prov = RowBatchProvenance(assessment_session="2026-12-11", rows_by_conid={1: row, 2: row})
    a, b = m.reg.record_rows(m.reg.begin(m.guard), m.batch, prov).items
    daily = m.sel.model_copy(update={"selected_ref": a.evidence_ref, "peer_refs": (b.evidence_ref,)})
    m.clock.mono_sec += 6
    assert not m.reg.resolve(daily.model_copy(update={"playbook_id": "orb"}), m.guard).ok
    assert m.reg.resolve(daily, m.guard).ok


@pytest.mark.asyncio
async def test_filtered_broker_row_can_be_inspected_without_qualifying_for_comparison(comparison_market):
    from models.agent_review import SetupSelection
    from services.agent_setup_review import resolve_setup

    m = comparison_market
    m.batch.items[0] = m.batch.items[0].model_copy(update={"filter_state": "filtered"})
    a, b = m.reg.record_rows(m.reg.begin(m.guard), m.batch, m.prov).items
    pair = m.sel.model_copy(update={"selected_ref": a.evidence_ref, "peer_refs": (b.evidence_ref,)})
    assert not m.reg.resolve(pair, m.guard).ok
    selection = SetupSelection(
        kind="setup", conid=1, connection_id=m.guard.connection_id,
        selected_ref=a.evidence_ref, snapshot_id="b1", source="broker",
    )
    result = await resolve_setup(selection, **_sources(m))
    assert result.status == "ready"
    assert result.findings[0].code == "setup_scanner_filtered"
    assert result.alert_proposal is None
    assert (await resolve_setup(selection.model_copy(update={"playbook_id": "bor"}), **_sources(m))).status == "unavailable"
    m.reg.record_board(m.reg.begin(m.guard), m.board.model_copy(update={"snapshot_id": "b2", "rows": []}), m.filters)
    assert (await resolve_setup(selection, **_sources(m))).status == "unavailable"
