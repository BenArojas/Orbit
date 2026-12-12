"""Pure domain logic for Guided Plain-English Options Copilot proposals."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from constants.index_contracts import get_index_spec
from domain.option_pricing import (
    classify_liquidity,
    estimate_single_leg_at_target,
    estimate_vertical_spread_at_target,
    expected_move,
    round_tick,
    vertical_spread_metrics,
)
from models.options_copilot import (
    MiniChainLeg,
    MiniChainStrike,
    OptionChoiceCard,
    OptionIntentRequest,
    PlainEnglishRiskCard,
    ProGreeksDetails,
)


def direction_right(direction: str) -> Literal["C", "P"]:
    return "P" if direction == "down" else "C"


def anchor_direction(direction: str) -> Literal["up", "down"]:
    return "down" if direction == "down" else "up"


def trigger_condition_for(direction: str) -> Literal["above", "below"]:
    return "below" if direction in ("down", "bounce") else "above"


def select_expiration(expirations: list[str], timeframe: str, today: date) -> tuple[str, int] | None:
    """Pick the best expiration YYYYMMDD for today / days / weeks timeframes."""
    bounds = {"today": (0, 2), "days": (5, 16), "weeks": (21, 50)}
    lo, hi = bounds.get(timeframe, (5, 16))
    parsed = [
        (raw, (date(int(raw[:4]), int(raw[4:6]), int(raw[6:8])) - today).days)
        for raw in expirations
        if len(raw) == 8 and raw.isdigit()
    ]
    parsed = [item for item in parsed if item[1] >= 0]
    if not parsed:
        return None
    target = (lo + hi) / 2.0
    in_band = [item for item in parsed if lo <= item[1] <= hi]
    return min(in_band or parsed, key=lambda item: abs(item[1] - target))


def derive_levels(
    spot: float,
    chart_levels: dict[str, float | None],
    request: OptionIntentRequest,
    dte: int,
) -> tuple[float, float, float | None]:
    """Resolve trigger, target, and optional stop levels from user input or chart levels."""
    move = expected_move(spot, max(dte, 1), atr_14=chart_levels.get("atr_14")) or max(spot * 0.015, 1.0)
    trigger = float(request.trigger_level) if request.trigger_level else spot
    target = float(request.target_level) if request.target_level else round(
        trigger - move if request.direction == "down" else trigger + move, 2
    )
    stop = float(request.stop_level) if request.stop_level else None
    return trigger, target, stop


def _leg_for(row: MiniChainStrike, right: Literal["C", "P"]) -> MiniChainLeg | None:
    return row.call if right == "C" else row.put


def _leg_ask_price(leg: MiniChainLeg) -> float | None:
    if leg.ask is not None and leg.ask > 0:
        return leg.ask
    if leg.mid is not None and leg.mid > 0:
        return leg.mid
    return leg.last if (leg.last is not None and leg.last > 0) else None


def _pick_by_delta(
    strikes: list[MiniChainStrike],
    right: Literal["C", "P"],
    target_abs_delta: float,
    spot: float,
) -> tuple[float, MiniChainLeg] | None:
    candidates = [
        (row.strike, leg)
        for row in strikes
        if (leg := _leg_for(row, right)) is not None and _leg_ask_price(leg) is not None
    ]
    if not candidates:
        return None
    with_delta = [c for c in candidates if c[1].pro_details.delta is not None]
    if with_delta:
        return min(with_delta, key=lambda c: abs(abs(c[1].pro_details.delta or 0.0) - target_abs_delta))
    offset = 0.0 if target_abs_delta >= 0.45 else (0.015 * spot if right == "C" else -0.015 * spot)
    return min(candidates, key=lambda c: abs(c[0] - (spot + offset)))


def _anchor_payload(ctx: dict) -> dict:
    return {
        "underlying_conid": ctx["underlying_conid"],
        "underlying_symbol": ctx["symbol"],
        "direction": anchor_direction(ctx["request"].direction),
        "trigger_price": str(round_tick(ctx["trigger"], 0.01)),
        "target_price": str(round_tick(ctx["target"], 0.01)),
        "stop_price": str(round_tick(ctx["stop"], 0.01)) if ctx["stop"] is not None else None,
        "trigger_condition": trigger_condition_for(ctx["request"].direction),
    }


def _single_headline(symbol: str, target: float, contracts: int, max_loss: Decimal, est_profit: float, budget: Decimal, unit_risk: Decimal, quoted: bool) -> str:
    if not quoted:
        return "Live bid/ask quote unavailable. Connect live option quotes or open Plan an option to set a manual limit."
    if contracts > 0:
        return f"Max you can lose: ${max_loss:,.0f}. Needs {symbol} to reach {target:,.2f} to estimate ~${est_profit:,.0f} profit."
    return f"Budget ${budget:,.0f} is below 1 contract (${unit_risk:,.0f})."


def _build_single_choice(tier: Literal["balanced", "high_leverage"], label: str, strike: float, leg: MiniChainLeg, ctx: dict) -> OptionChoiceCard:
    req = ctx["request"]
    liq_status, liq_warn = classify_liquidity(leg.bid, leg.ask, leg.volume)
    quoted = liq_status != "unavailable"
    limit_dec = round_tick(_leg_ask_price(leg) or 0.05, 0.05)
    unit_risk = limit_dec * Decimal(100) if quoted else Decimal("0.00")
    contracts = int(req.risk_budget // unit_risk) if (quoted and unit_risk > 0) else 0
    max_loss = unit_risk * contracts
    est_profit = 0.0
    if quoted:
        est_val = estimate_single_leg_at_target(
            spot=ctx["spot"], target_spot=ctx["target"], strike=strike, dte_days=ctx["dte"],
            right=leg.right, current_price=float(limit_dec), iv=leg.pro_details.iv,
            delta=leg.pro_details.delta, gamma=leg.pro_details.gamma,
        )
        est_profit = max(0.0, (est_val - float(limit_dec)) * 100.0 * max(contracts, 1))
    breakeven = strike + float(limit_dec) if leg.right == "C" else strike - float(limit_dec)
    draft = {
        "conid": leg.conid, "instrument": "option", "entry": str(limit_dec),
        "risk_budget": str(req.risk_budget), "horizon": "intraday" if req.timeframe == "today" else "swing",
        "watching": True, "option_anchor": _anchor_payload(ctx),
    }
    return OptionChoiceCard(
        tier=tier, label=label, instrument="option", pro_details=leg.pro_details, suggested_draft=draft,
        strategy_summary=f"{ctx['symbol']} {ctx['expiration']} ${strike:g} {'Call' if leg.right == 'C' else 'Put'} (single leg)",
        risk_card=PlainEnglishRiskCard(
            headline=_single_headline(ctx["symbol"], ctx["target"], contracts, max_loss, est_profit, req.risk_budget, unit_risk, quoted),
            max_loss=str(max_loss), estimated_profit_at_target=f"{est_profit:.2f}", breakeven=f"{breakeven:.2f}",
            contracts=contracts, net_cost_per_contract=str(unit_risk), liquidity_status=liq_status, liquidity_warning=liq_warn,
        ),
    )


def _pick_spread_legs(strikes: list[MiniChainStrike], right: Literal["C", "P"], spot: float, target: float):
    long_pick = _pick_by_delta(strikes, right, 0.50, spot)
    if long_pick is None:
        return None
    long_strike, long_leg = long_pick
    if classify_liquidity(long_leg.bid, long_leg.ask, long_leg.volume)[0] == "unavailable":
        return None
    valid_shorts = [
        (r.strike, leg)
        for r in strikes
        if (r.strike > long_strike if right == "C" else r.strike < long_strike)
        and (leg := _leg_for(r, right)) is not None
        and leg.bid is not None and leg.bid > 0
        and leg.ask is not None and leg.ask >= leg.bid
    ]
    if not valid_shorts:
        return None
    short_strike, short_leg = min(valid_shorts, key=lambda c: abs(c[0] - target))
    raw_debit = long_leg.ask - short_leg.bid
    width = abs(short_strike - long_strike)
    if raw_debit <= 0 or raw_debit >= width:
        return None
    debit_dec = round_tick(raw_debit, 0.05)
    if debit_dec <= 0 or debit_dec >= Decimal(str(width)):
        return None
    return long_strike, long_leg, short_strike, short_leg, debit_dec


def _spread_draft(long_strike: float, long_leg: MiniChainLeg, short_strike: float, short_leg: MiniChainLeg, debit_dec: Decimal, right: Literal["C", "P"], ctx: dict) -> dict:
    req = ctx["request"]
    return {
        "conid": long_leg.conid, "instrument": "option_spread", "entry": str(debit_dec),
        "risk_budget": str(req.risk_budget), "horizon": "intraday" if req.timeframe == "today" else "swing",
        "watching": True, "option_anchor": _anchor_payload(ctx),
        "spread": {
            "spread_type": "bull_call" if right == "C" else "bear_put",
            "long_conid": long_leg.conid, "short_conid": short_leg.conid,
            "long_strike": str(Decimal(str(long_strike))), "short_strike": str(Decimal(str(short_strike))),
            "expiry": ctx["expiration"], "right": right,
            "underlying_conid": ctx["underlying_conid"], "underlying_symbol": ctx["symbol"],
        },
    }


def _spread_pro_details(long_leg: MiniChainLeg, short_leg: MiniChainLeg, dte: int) -> ProGreeksDetails:
    ld, sd = long_leg.pro_details.delta, short_leg.pro_details.delta
    net_delta = round(ld - sd, 4) if (ld is not None and sd is not None) else ld
    return ProGreeksDetails(
        delta=net_delta, gamma=long_leg.pro_details.gamma, theta=long_leg.pro_details.theta,
        vega=long_leg.pro_details.vega, iv=long_leg.pro_details.iv, dte=dte,
    )


def _build_spread_choice(strikes: list[MiniChainStrike], right: Literal["C", "P"], ctx: dict) -> OptionChoiceCard | None:
    picked = _pick_spread_legs(strikes, right, ctx["spot"], ctx["target"])
    if picked is None:
        return None
    long_strike, long_leg, short_strike, short_leg, debit_dec = picked
    req = ctx["request"]
    m = vertical_spread_metrics(
        long_strike=Decimal(str(long_strike)), short_strike=Decimal(str(short_strike)),
        net_debit=debit_dec, right=right, risk_budget=req.risk_budget,
    )
    contracts = int(m["contracts"])
    est_val = estimate_vertical_spread_at_target(
        spot=ctx["spot"], target_spot=ctx["target"], long_strike=long_strike, short_strike=short_strike,
        dte_days=ctx["dte"], right=right, current_debit=float(debit_dec), iv=long_leg.pro_details.iv,
    )
    est_profit = max(0.0, (est_val - float(debit_dec)) * 100.0 * max(contracts, 1))
    liq_status, liq_warn = classify_liquidity(long_leg.bid, long_leg.ask, long_leg.volume)
    headline = (
        f"Max you can lose: ${m['max_loss']:.0f}. Needs {ctx['symbol']} to reach {ctx['target']:.2f} "
        f"to estimate ~${est_profit:.0f} profit (capped at ${m['max_profit']:.0f})."
        if contracts > 0 else f"Budget ${req.risk_budget:.0f} is below 1 spread (${m['unit_risk']:.0f})."
    )
    return OptionChoiceCard(
        tier="steady", label="Steady (Debit Spread)", instrument="option_spread",
        strategy_summary=f"{ctx['symbol']} {ctx['expiration']} ${long_strike:g}/${short_strike:g} {'Bull Call' if right == 'C' else 'Bear Put'} Spread",
        risk_card=PlainEnglishRiskCard(
            headline=headline, max_loss=str(m["max_loss"]), estimated_profit_at_target=f"{est_profit:.2f}",
            breakeven=f"{m['breakeven']:.2f}", contracts=contracts, net_cost_per_contract=str(m["unit_risk"]),
            liquidity_status=liq_status, liquidity_warning=liq_warn,
        ),
        pro_details=_spread_pro_details(long_leg, short_leg, ctx["dte"]),
        suggested_draft=_spread_draft(long_strike, long_leg, short_strike, short_leg, debit_dec, right, ctx),
    )


def _smaller_underlying_hint(symbol: str, budget: Decimal, choices: list[OptionChoiceCard]) -> str | None:
    spec = get_index_spec(symbol)
    if not (spec and spec.smaller_alternative and spec.smaller_budget_threshold):
        return None
    quoted = [c for c in choices if c.risk_card.liquidity_status != "unavailable"]
    if not quoted:
        return None
    if float(budget) < spec.smaller_budget_threshold or all(c.risk_card.contracts == 0 for c in quoted):
        return (
            f"Budget ${budget:.0f} is tight for {symbol}. "
            f"Consider {spec.smaller_alternative} (1/10th-size Mini-{symbol}) for tighter sizing."
        )
    return None


def build_copilot_choices(
    *, request: OptionIntentRequest, underlying_conid: int, symbol: str, spot: float,
    expiration: str, dte: int, strikes: list[MiniChainStrike], chart_levels: dict[str, float | None],
) -> tuple[list[OptionChoiceCard], str | None]:
    """Build the 3 plain-English option choices and optional smaller-underlying hint."""
    right = direction_right(request.direction)
    trigger, target, stop = derive_levels(spot, chart_levels, request, dte)
    ctx = {
        "request": request, "underlying_conid": underlying_conid, "symbol": symbol, "spot": spot,
        "expiration": expiration, "dte": dte, "trigger": trigger, "target": target, "stop": stop,
    }
    choices: list[OptionChoiceCard] = []
    if (steady := _build_spread_choice(strikes, right, ctx)) is not None:
        choices.append(steady)
    if (bal := _pick_by_delta(strikes, right, 0.50, spot)) is not None:
        choices.append(_build_single_choice("balanced", "Balanced (~0.50 Delta)", bal[0], bal[1], ctx))
    if (lev := _pick_by_delta(strikes, right, 0.30, spot)) is not None:
        choices.append(_build_single_choice("high_leverage", "High-Leverage (~0.30 Delta)", lev[0], lev[1], ctx))
    return choices, _smaller_underlying_hint(symbol, request.risk_budget, choices)
