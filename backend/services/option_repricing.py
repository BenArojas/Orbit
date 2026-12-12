"""Level-anchored live option and vertical-spread re-pricing over TwsQuotePool."""
from __future__ import annotations

import asyncio
from datetime import date, datetime
from decimal import Decimal

from domain.option_pricing import (
    classify_liquidity,
    estimate_single_leg_at_target,
    estimate_vertical_spread_at_target,
    round_tick,
    vertical_spread_metrics,
)
from models.plan_engine import PlanDraft
from services.market_data_quality import QUOTE_MAX_AGE_SECONDS
from services.plan_values import number


def live_underlying_price(quote, now: datetime) -> float | None:
    """Return underlying price only when quote is active (not frozen/unavailable/stale)."""
    if quote is None:
        return None
    mdt = str(getattr(quote, "market_data_type", "unknown") or "unknown")
    if mdt in ("frozen", "delayed_frozen", "unavailable"):
        return None
    received = getattr(quote, "received_at", None)
    if received is not None:
        ts = datetime.fromisoformat(received) if isinstance(received, str) else received
        if ts.tzinfo is None or not 0 <= (now - ts).total_seconds() <= QUOTE_MAX_AGE_SECONDS:
            return None
    for attr in ("last", "bid", "ask"):
        val = getattr(quote, attr, None)
        if val is not None and val > 0:
            return float(val)
    return None


def fresh_comparison_quote(row: dict, now: datetime) -> datetime | None:
    if row.get("market_data_type") != "live":
        return None
    try:
        received = row.get("received_at")
        timestamp = datetime.fromisoformat(received) if isinstance(received, str) else received
        if isinstance(timestamp, datetime) and timestamp.tzinfo and 0 <= (now - timestamp).total_seconds() <= QUOTE_MAX_AGE_SECONDS:
            return timestamp
    except ValueError:
        pass
    return None


def _dte_days(expiry: str | None, now: datetime) -> float:
    if expiry and len(expiry) == 8 and expiry.isdigit():
        exp = date(int(expiry[:4]), int(expiry[4:6]), int(expiry[6:8]))
        return float(max(0, (exp - now.date()).days))
    return 5.0


def evaluate_anchor_state(draft: PlanDraft, underlying_price: float | None) -> dict:
    """Evaluate underlying trigger, target, and stop-alert state."""
    anchor = draft.option_anchor
    if anchor is None or underlying_price is None:
        return {"trigger_state": "unavailable", "trigger_distance": None, "stop_alert": False}
    trigger, target = float(anchor.trigger_price), float(anchor.target_price)
    stop = float(anchor.stop_price) if anchor.stop_price is not None else None
    stop_alert = bool(stop is not None and (underlying_price <= stop if anchor.direction == "up" else underlying_price >= stop))
    target_hit = (underlying_price >= target) if anchor.direction == "up" else (underlying_price <= target)
    triggered = (underlying_price >= trigger) if anchor.trigger_condition == "above" else (underlying_price <= trigger)
    distance = round(underlying_price - trigger, 4)
    near_band = max(abs(trigger) * 0.002, 0.5)
    state = (
        "stop_alert" if stop_alert else "target_reached" if target_hit
        else "triggered" if triggered else "near" if abs(distance) <= near_band else "waiting"
    )
    return {"trigger_state": state, "trigger_distance": str(distance), "stop_alert": stop_alert}


def compute_option_reprice(
    *, draft: PlanDraft, metadata: dict, underlying_quote, long_quote, short_quote=None, now: datetime,
) -> dict:
    """Compute live option/spread bid/ask, contracts for budget, and target payoff."""
    spot = live_underlying_price(underlying_quote, now)
    anchor_info = evaluate_anchor_state(draft, spot)
    if draft.instrument == "option_spread" and draft.spread is not None:
        return _reprice_spread(draft, spot, anchor_info, long_quote, short_quote, now)
    return _reprice_single(draft, metadata, spot, anchor_info, long_quote, now)


def _reprice_single(draft: PlanDraft, metadata: dict, spot: float | None, anchor_info: dict, quote, now: datetime) -> dict:
    bid, ask = getattr(quote, "bid", None), getattr(quote, "ask", None)
    mid = round((bid + ask) / 2.0, 4) if (bid is not None and ask is not None and ask > 0) else getattr(quote, "last", None)
    spread = round(ask - bid, 4) if (bid is not None and ask is not None and ask >= bid) else None
    liq_status, liq_warn = classify_liquidity(bid, ask, getattr(quote, "volume", None))
    suggested = round_tick(ask if (ask is not None and ask > 0) else (mid or float(draft.entry)), float(metadata.get("min_tick") or 0.05))
    contracts = int(draft.risk_budget // (suggested * Decimal(100)))
    est_payoff = _single_target_payoff(draft, metadata, spot, quote, suggested, contracts, now)
    return {
        **anchor_info, "underlying_price": spot, "bid": bid, "ask": ask, "mid": mid, "spread": spread,
        "liquidity_status": liq_status, "liquidity_warning": liq_warn, "suggested_limit": str(suggested),
        "contracts_for_budget": contracts, "max_loss": str(suggested * Decimal(100) * contracts),
        "estimated_payoff_at_target": est_payoff,
    }


def _single_target_payoff(draft, metadata, spot, quote, suggested, contracts, now) -> str | None:
    if not (spot and draft.option_anchor is not None and metadata.get("strike") and metadata.get("right")):
        return None
    greeks = getattr(quote, "greeks", None) or {}
    tgt = estimate_single_leg_at_target(
        spot=spot, target_spot=float(draft.option_anchor.target_price), strike=float(metadata["strike"]),
        dte_days=_dte_days(metadata.get("expiry"), now), right=metadata["right"],
        current_price=float(suggested), iv=greeks.get("impliedVol"), delta=greeks.get("delta"), gamma=greeks.get("gamma"),
    )
    return f"{max(0.0, (tgt - float(suggested)) * 100.0 * max(contracts, 1)):.2f}"


def _spread_quotes(long_q, short_q, fallback: float) -> tuple[float | None, float | None, float, float | None]:
    lb, la = getattr(long_q, "bid", None), getattr(long_q, "ask", None)
    sb, sa = getattr(short_q, "bid", None), getattr(short_q, "ask", None)
    net_bid = float(number(lb) - number(sa)) if (lb is not None and sa is not None) else None
    net_ask = float(number(la) - number(sb)) if (la is not None and sb is not None) else None
    net_mid = round((net_bid + net_ask) / 2.0, 4) if (net_bid is not None and net_ask is not None) else fallback
    net_spread = float(number(net_ask) - number(net_bid)) if (net_bid is not None and net_ask is not None and net_ask >= net_bid) else None
    return net_bid, net_ask, net_mid, net_spread


def _reprice_spread(draft: PlanDraft, spot: float | None, anchor_info: dict, long_q, short_q, now: datetime) -> dict:
    sp = draft.spread
    net_bid, net_ask, net_mid, net_spread = _spread_quotes(long_q, short_q, float(draft.entry))
    liq_status, liq_warn = classify_liquidity(net_bid, net_ask)
    width = float(abs(sp.short_strike - sp.long_strike))
    raw_limit = net_ask if (net_ask is not None and 0 < net_ask < width) else float(draft.entry)
    suggested = min(round_tick(raw_limit, 0.05), round_tick(width - 0.05, 0.05))
    m = vertical_spread_metrics(
        long_strike=sp.long_strike, short_strike=sp.short_strike,
        net_debit=suggested, right=sp.right, risk_budget=draft.risk_budget,
    )
    est_payoff = None
    if spot and draft.option_anchor is not None:
        iv = (getattr(long_q, "greeks", None) or {}).get("impliedVol")
        tgt = estimate_vertical_spread_at_target(
            spot=spot, target_spot=float(draft.option_anchor.target_price),
            long_strike=float(sp.long_strike), short_strike=float(sp.short_strike),
            dte_days=_dte_days(sp.expiry, now), right=sp.right, current_debit=float(suggested), iv=iv,
        )
        est_payoff = f"{max(0.0, (tgt - float(suggested)) * 100.0 * max(int(m['contracts']), 1)):.2f}"
    return {
        **anchor_info, "underlying_price": spot, "bid": net_bid, "ask": net_ask, "mid": net_mid, "spread": net_spread,
        "liquidity_status": liq_status, "liquidity_warning": liq_warn, "suggested_limit": str(suggested),
        "contracts_for_budget": int(m["contracts"]), "max_loss": str(m["max_loss"]), "max_profit": str(m["max_profit"]),
        "estimated_payoff_at_target": est_payoff,
    }


async def snapshot_option_live(engine, draft: PlanDraft, metadata: dict) -> dict:
    """Fetch underlying + option leg quotes in parallel via adapter/TwsQuotePool and re-price."""
    conids = [draft.conid]
    if draft.instrument == "option_spread" and draft.spread is not None:
        conids.append(draft.spread.short_conid)
    if draft.option_anchor is not None:
        conids.append(draft.option_anchor.underlying_conid)
    metas = await asyncio.gather(*(engine.adapter.contract_metadata(c) for c in conids))
    quotes = await asyncio.gather(*(engine.adapter.get_quote(c, contract_info=m) for c, m in zip(conids, metas)))
    by_conid = dict(zip(conids, quotes))
    return compute_option_reprice(
        draft=draft, metadata=metadata,
        underlying_quote=by_conid.get(draft.option_anchor.underlying_conid) if draft.option_anchor else None,
        long_quote=by_conid.get(draft.conid),
        short_quote=by_conid.get(draft.spread.short_conid) if draft.spread else None,
        now=engine.now(),
    )
