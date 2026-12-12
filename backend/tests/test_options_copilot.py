"""Tests for Guided Plain-English Options Copilot, Mini Option Chain, and Level-Anchored Re-pricing."""
from __future__ import annotations

from datetime import date, datetime, timezone

from domain.option_pricing import black_scholes_price, classify_liquidity, expected_move
from domain.options_copilot import build_copilot_choices, select_expiration
from models.options_copilot import MiniChainLeg, MiniChainStrike, OptionIntentRequest, ProGreeksDetails
from models.plan_engine import PlanDraft
from models.tws_execution_assistant import QuoteSnapshot
from services.option_repricing import compute_option_reprice


def _mini_chain_spx() -> list[MiniChainStrike]:
    rows = []
    for idx, strike in enumerate([5950.0, 5960.0, 5970.0, 5980.0, 5990.0]):
        put_delta = [-0.28, -0.36, -0.44, -0.52, -0.62][idx]
        put_bid = [4.0, 6.0, 8.5, 11.5, 16.0][idx]
        put_ask = put_bid + 0.20
        rows.append(MiniChainStrike(
            strike=strike, is_atm=(strike == 5980.0),
            put=MiniChainLeg(
                conid=8000 + idx, right="P", bid=put_bid, ask=put_ask, mid=(put_bid + put_ask) / 2,
                last=put_ask, spread=0.20, spread_pct=0.02, volume=500.0, liquidity_status="liquid",
                pro_details=ProGreeksDetails(delta=put_delta, gamma=0.015, theta=-2.1, vega=1.4, iv=0.18, dte=1),
            ),
        ))
    return rows


def test_black_scholes_and_expected_move_math():
    assert 2.0 < black_scholes_price(spot=100.0, strike=100.0, dte_days=30, iv=0.20, right="C") < 3.5
    em_iv = expected_move(5980.0, 1.0, iv=0.16)
    assert em_iv is not None and 50.0 < em_iv < 70.0
    status, warn = classify_liquidity(1.0, 1.4, 50.0)
    assert status == "wide_spread" and warn is not None


def test_select_expiration_by_timeframe():
    exps = ["20261207", "20261211", "20261218", "20270115"]
    today = date(2026, 12, 7)
    assert select_expiration(exps, "today", today) == ("20261207", 0)
    assert select_expiration(exps, "days", today) == ("20261218", 11)
    assert select_expiration(exps, "weeks", today) == ("20270115", 39)


def test_guided_copilot_proposes_3_tiers_and_xsp_hint_on_small_budget():
    req = OptionIntentRequest(symbol="SPX", direction="down", timeframe="today", risk_budget="400", trigger_level="5980", target_level="5950")
    choices, hint = build_copilot_choices(
        request=req, underlying_conid=416904, symbol="SPX", spot=5982.0, expiration="20261208",
        dte=1, strikes=_mini_chain_spx(), chart_levels={"atr_14": 45.0},
    )
    assert [c.tier for c in choices] == ["steady", "balanced", "high_leverage"]
    assert hint is not None and "XSP" in hint
    for choice in choices:
        PlanDraft.model_validate(choice.suggested_draft)


def _anchored_put_draft() -> PlanDraft:
    return PlanDraft.model_validate({
        "conid": 8003, "instrument": "option", "entry": "11.70", "risk_budget": "2500", "horizon": "intraday", "watching": True,
        "option_anchor": {
            "underlying_conid": 416904, "underlying_symbol": "SPX", "direction": "down",
            "trigger_price": "5980", "target_price": "5950", "stop_price": "5995", "trigger_condition": "below",
        },
    })


def test_level_anchored_live_repricing_rejects_frozen_and_flags_stop():
    draft = _anchored_put_draft()
    meta = {"strike": 5980.0, "right": "P", "expiry": "20261208", "min_tick": 0.05}
    now = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
    live = compute_option_reprice(
        draft=draft, metadata=meta,
        underlying_quote=QuoteSnapshot(last=5978.0, market_data_type="live", received_at=now.isoformat()),
        long_quote=QuoteSnapshot(bid=11.80, ask=12.00, volume=400.0, greeks={"delta": -0.52, "gamma": 0.015, "impliedVol": 0.18}),
        now=now,
    )
    assert live["trigger_state"] == "triggered" and live["contracts_for_budget"] == 2
    frozen = compute_option_reprice(
        draft=draft, metadata=meta,
        underlying_quote=QuoteSnapshot(close=5970.0, market_data_type="frozen"),
        long_quote=QuoteSnapshot(bid=11.80, ask=12.00), now=now,
    )
    assert frozen["trigger_state"] == "unavailable"
    stopped = compute_option_reprice(
        draft=draft, metadata=meta,
        underlying_quote=QuoteSnapshot(last=5996.0, market_data_type="live", received_at=now.isoformat()),
        long_quote=QuoteSnapshot(bid=7.00, ask=7.20), now=now,
    )
    assert stopped["trigger_state"] == "stop_alert" and stopped["stop_alert"] is True


def test_guided_copilot_does_not_fabricate_profit_or_size_without_live_quotes():
    unquoted = [
        MiniChainStrike(
            strike=7045.0, is_atm=True,
            call=MiniChainLeg(
                conid=9101, right="C", bid=None, ask=None, mid=0.05, last=0.05,
                liquidity_status="unavailable", liquidity_warning="Live bid/ask quote unavailable.",
                pro_details=ProGreeksDetails(dte=0),
            ),
        ),
        MiniChainStrike(
            strike=7095.0, is_atm=False,
            call=MiniChainLeg(
                conid=9102, right="C", bid=None, ask=None, mid=0.05, last=0.05,
                liquidity_status="unavailable", liquidity_warning="Live bid/ask quote unavailable.",
                pro_details=ProGreeksDetails(dte=0),
            ),
        ),
    ]
    req = OptionIntentRequest(symbol="SPX", direction="up", timeframe="today", risk_budget="500")
    choices, _ = build_copilot_choices(
        request=req, underlying_conid=416904, symbol="SPX", spot=7046.57, expiration="20261211",
        dte=0, strikes=unquoted, chart_levels={"atr_14": 60.0},
    )
    assert len(choices) == 2
    for choice in choices:
        assert choice.risk_card.contracts == 0
        assert choice.risk_card.estimated_profit_at_target == "0.00"
        assert "Live bid/ask quote unavailable" in choice.risk_card.headline

def test_copilot_omits_one_sided_spread_and_suppresses_xsp_hint_when_unquoted():
    one_sided = [
        MiniChainStrike(
            strike=7045.0, is_atm=True,
            call=MiniChainLeg(
                conid=9201, right="C", bid=None, ask=12.0, mid=12.0, last=12.0,
                liquidity_status="unavailable", liquidity_warning="Live bid/ask quote unavailable.",
                pro_details=ProGreeksDetails(delta=0.50, dte=1),
            ),
        ),
        MiniChainStrike(
            strike=7055.0, is_atm=False,
            call=MiniChainLeg(
                conid=9202, right="C", bid=2.80, ask=3.00, mid=2.90, last=2.90,
                liquidity_status="liquid",
                pro_details=ProGreeksDetails(delta=0.30, dte=1),
            ),
        ),
    ]
    req = OptionIntentRequest(symbol="SPX", direction="up", timeframe="today", risk_budget="2000")
    choices, hint = build_copilot_choices(
        request=req, underlying_conid=416904, symbol="SPX", spot=7046.57, expiration="20261211",
        dte=1, strikes=one_sided, chart_levels={"atr_14": 60.0},
    )
    assert all(c.tier != "steady" for c in choices)

    unquoted_only = [one_sided[0]]
    u_choices, u_hint = build_copilot_choices(
        request=req, underlying_conid=416904, symbol="SPX", spot=7046.57, expiration="20261211",
        dte=1, strikes=unquoted_only, chart_levels={"atr_14": 60.0},
    )
    assert len(u_choices) == 2
    assert u_hint is None
    empty_choices, empty_hint = build_copilot_choices(
        request=req, underlying_conid=416904, symbol="SPX", spot=7046.57, expiration="20261211",
        dte=1, strikes=[], chart_levels={"atr_14": 60.0},
    )
    assert empty_choices == [] and empty_hint is None
