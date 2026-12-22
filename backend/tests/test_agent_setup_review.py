from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from benchmarks.agent_phase2d_fixtures import CASES, _publish, _rows, build_market
from domain.agent_setup_review import REVIEW_CODES, REVIEW_FACTS
from models.agent_review import SetupSelection
from services.agent_setup_review import resolve_setup
from services.comparison_registry import extract_scope_guard

CASES_BY_NAME = {case.name: case for case in CASES}


def _market(case_name):
    return build_market(CASES_BY_NAME[case_name], "openai", "gpt-6-luna")


def _selection(market, **overrides):
    payload = {
        **market.request.selection.model_dump(mode="json"),
        "kind": "setup",
        "conid": 101,
        "timeframe": "1d",
        **overrides,
    }
    return SetupSelection.model_validate(payload)


async def _resolve(market, selection):
    result = await resolve_setup(
        selection, adapter=market.adapter, db=market.db, rs=market.rs, assessment=market.assessment,
    )
    assert all(finding.code in REVIEW_CODES and set(finding.facts) <= REVIEW_FACTS for finding in result.findings)
    assert "facts" not in result.model_dump_json()
    return result


def _by_code(result):
    return {finding.code: finding for finding in result.findings}


@pytest.mark.asyncio
async def test_setup_review_provides_peer_counterpoint_and_recheck():
    market = _market("conflicting_factors")
    result = await _resolve(market, _selection(market))
    assert result.status == "ready"
    objection = _by_code(result)["setup_comparison_objection"]
    assert "PHASE2D_ROW_1 has stronger sector evidence" in objection.detail
    assert "selected setup has higher published RS" in objection.detail
    assert objection.facts == ["peer_b_sector_stronger", "peer_b_rs_counterpoint"]
    assert objection.recheck == "Recheck the next completed sector session."
    assert "setup_rules_passed" in _by_code(result)
    assert result.observed_at == datetime(2026, 12, 11, 21, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_swapping_peers_preserves_balanced_result_and_both_sides():
    market = _market("balanced_peer_objections")
    selection = _selection(market)
    old = await _resolve(market, selection)
    reordered = await _resolve(market, selection.model_copy(update={"peer_refs": selection.peer_refs[::-1]}))
    before = _by_code(old)["setup_comparison_balanced"]
    after = _by_code(reordered)["setup_comparison_balanced"]
    assert before.evidence == after.evidence
    assert len(before.evidence) == 2
    assert all("The selected setup has" in objection for objection in before.evidence)
    assert "setup_comparison_objection" not in _by_code(reordered)


@pytest.mark.asyncio
async def test_single_setup_reports_failed_and_missing_rules_without_raw_details():
    case = CASES_BY_NAME["decisive_sector"]
    market = _market(case.name)
    rows = _rows(case, case.playbook)
    rules = rows[0].analysis["playbooks"][0]["rules"]
    rules[1].update({"pass": False, "value": "PRIVATE_UNTRUSTED_RULE_VALUE"})
    rules[2].update({"pass": None, "coverage": "unavailable"})

    registry = market.adapter._discovery_evidence.comparisons
    refs = _publish(registry, extract_scope_guard(market.adapter), rows, case, case.playbook)
    result = await _resolve(market, _selection(
        market, selected_ref=refs.selected_ref, sector_ref=refs.sector_ref, peer_refs=[],
    ))
    assert result.status == "ready"
    finding = _by_code(result)["setup_rules_failed"]
    assert "rule_above_sma_50_failed" in finding.facts
    assert "rule_verified_recent_breakout_missing" in finding.facts
    assert "PRIVATE_UNTRUSTED_RULE_VALUE" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_expired_quote_drops_price_distance_preserving_session_facts():
    market = _market("decisive_sector")
    observed_at = market.now_utc()

    def warm_quote(conid, *, max_age_sec):
        assert conid == 101 and max_age_sec == 5
        return SimpleNamespace(last=105.0, market_data_type="live"), observed_at, False

    market.adapter._quote_pool = SimpleNamespace(get_warm_with_meta=warm_quote)
    selection = _selection(market, peer_refs=[])
    fresh = await _resolve(market, selection)
    assert fresh.status == "ready"
    assert fresh.valid_until == observed_at + timedelta(seconds=5)
    assert _by_code(fresh)["setup_price_distance"].facts == ["price_above_level"]

    market.clock.elapsed = 6
    stale = await _resolve(market, selection)
    assert stale.status == "ready"
    assert fresh.observed_at == stale.observed_at
    assert "setup_price_distance" not in _by_code(stale)
    assert "setup_price_distance_missing" in _by_code(stale)
    assert fresh.fingerprint != stale.fingerprint
    assert _by_code(fresh)["setup_market_context"] == _by_code(stale)["setup_market_context"]


@pytest.mark.asyncio
async def test_orb_spread_expiry_removes_quote_rule_and_comparison():
    market = _market("orb_spread_expired")
    selection = _selection(market, kind="chart", timeframe="5min")
    fresh = await _resolve(market, selection)
    assert fresh.status == "ready"
    assert fresh.observed_at == datetime(2026, 12, 14, 14, 50, tzinfo=timezone.utc)
    assert "setup_comparison_objection" in _by_code(fresh)

    market.mutate("spread_expired")
    stale = await _resolve(market, selection)
    findings = _by_code(stale)
    assert stale.status == "ready"
    assert stale.observed_at == fresh.observed_at
    assert "setup_comparison_objection" not in findings
    assert "setup_orb_spread_expired" in findings
    assert "rule_spread_cents_missing" in findings["setup_rules_missing"].facts
    assert "setup_market_context" in findings


@pytest.mark.asyncio
async def test_contract_timeframe_and_scope_are_bound_to_verified_evidence():
    market = _market("decisive_sector")
    base = _selection(market, kind="chart", peer_refs=[])
    daily = await _resolve(market, base)
    weekly = await _resolve(market, base.model_copy(update={"timeframe": "1w"}))
    wrong_contract = await _resolve(market, base.model_copy(update={"conid": 102}))
    missing_ref = await _resolve(market, base.model_copy(update={"selected_ref": None}))
    assert daily.observed_at is not None and weekly.observed_at is None
    assert "setup_chart_observation_missing" in _by_code(weekly)
    assert daily.fingerprint != weekly.fingerprint
    assert wrong_contract.status == "changed" and not wrong_contract.fingerprint
    assert missing_ref.status == "insufficient" and not missing_ref.fingerprint
    market.mutate("account_changed")
    assert (await _resolve(market, base)).status == "unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation,status", [
    ("rows_expired", "unavailable"), ("rules_changed", "changed"), ("member_removed", "unavailable"),
])
async def test_stale_or_changed_evidence_does_not_publish_findings(mutation, status):
    market = _market("decisive_sector")
    selection = _selection(market)
    market.mutate(mutation)
    result = await _resolve(market, selection)
    assert result.status == status
    assert not result.fingerprint
    assert "setup_comparison_objection" not in _by_code(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("last,direction", [(105.0, "crosses_below"), (100.0, "crosses_above"), (104.5, None)])
async def test_chart_alert_uses_only_fresh_verified_level(last, direction):
    from services.agent_privacy import review_payload

    market = _market("decisive_sector")
    observed = market.now_utc()
    quote = SimpleNamespace(last=last, market_data_type="live")
    market.adapter._quote_pool = SimpleNamespace(get_warm_with_meta=lambda *a, **kw: (quote, observed, False))
    selection = _selection(market, kind="chart", peer_refs=[])
    fresh = await _resolve(market, selection)
    if direction is None:
        assert fresh.alert_proposal is None
        return
    assert fresh.alert_proposal.model_dump() == {"conid": 101, "price": 104.5, "direction": direction}
    payload = review_payload("chart", fresh, "Explain the rules", ["prepareAlert", "priceAlert"])
    assert "Prepare alert" in payload and "Create alert" in payload
    assert direction not in payload
    assert payload and "104.5" not in payload and "alert_proposal" not in payload
    assert (await _resolve(market, _selection(market, peer_refs=[]))).alert_proposal is None
    assert (await _resolve(market, selection.model_copy(update={"timeframe": "1w"}))).alert_proposal is None
    market.clock.elapsed = 6
    assert (await _resolve(market, selection)).alert_proposal is None


@pytest.mark.asyncio
@pytest.mark.parametrize("timeframe", ["1d", "1min"])
async def test_direct_chart_review_binds_completed_bar_to_scope_and_interval(timeframe):
    from services.agent_chart_review import register_chart
    from services.agent_privacy import review_payload

    market = _market("decisive_sector")
    guard = extract_scope_guard(market.adapter)
    stamp = datetime.now(timezone.utc) - timedelta(days=1)
    bar = {"time": int(stamp.timestamp()), "open": 141.19, "close": 142.37}
    chart = {"completed_bars_only": True, "timeframe": timeframe, "conid": 101, "candles": [bar]}
    register_chart(market.adapter, guard, chart, False)
    selection = SetupSelection(
        kind="chart", connection_id=guard.connection_id, timeframe=timeframe, conid=101, chart_ref=chart["chart_ref"],
    )
    result = await _resolve(market, selection)
    assert result.status == "ready" and result.alert_proposal is None
    assert result.observed_at.timestamp() == bar["time"]
    payload = review_payload("chart", result, "Explain")
    assert "chart_close_above_open" in payload and "141.19" not in payload
    for changed in ({"conid": 102}, {"timeframe": "1w"}, {"include_extended": True}, {"connection_id": "other"}):
        assert (await _resolve(market, selection.model_copy(update=changed))).status == "changed"
    bar["close"] = 140
    register_chart(market.adapter, guard, chart, False)
    assert (await _resolve(market, selection)).status == "changed"
    market.mutate("account_changed")
    assert (await _resolve(market, selection.model_copy(update={"chart_ref": chart["chart_ref"]}))).status == "changed"
