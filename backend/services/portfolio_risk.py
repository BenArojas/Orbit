"""Service layer assembling live positions, stops, sectors, and daily bars for Portfolio Risk Lens."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from domain.portfolio_risk import PositionInput, compute_plan_correlation, compute_portfolio_risk
from services.plan_analysis import completed_bars


def _stops_by_conid_and_side(open_orders: list[Any]) -> dict[tuple[int, str], list[tuple[Decimal, Decimal]]]:
    stops: dict[tuple[int, str], list[tuple[Decimal, Decimal]]] = {}
    for order in open_orders:
        if getattr(order, "order_type", "") not in {"STP", "STP LMT", "TRAIL", "TRAIL LIMIT"}:
            continue
        px = getattr(order, "stop_price", None)
        side = str(getattr(order, "side", "")).upper()
        qty = getattr(order, "quantity", None)
        if px is not None and side in {"BUY", "SELL"} and qty is not None and float(qty) > 0:
            stops.setdefault((int(order.conid), side), []).append((Decimal(str(qty)), Decimal(str(px))))
    return stops


async def _load_cached_daily_series(db: Any, conid: int, data: Any | None = None) -> list[dict[str, Any]]:
    cached = await db.load_daily_bars(conid)
    fresh = False
    if len(cached.bars) >= 60 and cached.last_bar_date:
        try:
            from datetime import date as _date
            age = (datetime.now(timezone.utc).date() - _date.fromisoformat(cached.last_bar_date)).days
            fresh = age <= 7
        except ValueError:
            fresh = False
    if fresh:
        return [
            {"date": datetime.fromtimestamp(b["t"] / 1000, timezone.utc).date().isoformat(), "c": b["c"]}
            for b in cached.bars[-90:]
        ]
    if data is not None:
        try:
            raw = await data.history(conid, period="6m", bar="1d")
            bars = completed_bars(raw, datetime.now(timezone.utc))
            if bars:
                return bars[-90:]
        except Exception:
            pass
    if len(cached.bars) >= 20:
        return [
            {"date": datetime.fromtimestamp(b["t"] / 1000, timezone.utc).date().isoformat(), "c": b["c"]}
            for b in cached.bars[-90:]
        ]
    return []


async def _sector_for_conid(db: Any, conid: int) -> tuple[str, str | None]:
    meta = await db.get_cached_contract_metadata(conid)
    if not meta:
        return "Unknown", None
    sector = str(meta.get("sector") or meta.get("sector_name") or meta.get("industry") or "").strip()
    etf = meta.get("sector_etf")
    return (sector or (str(etf) if etf else "Unknown")), (str(etf) if etf else None)


def _position_risk_at_stop(pos: Any, matching_stops: list[tuple[Decimal, Decimal]]) -> tuple[float | None, bool]:
    signed_qty = float(pos.position)
    qty = abs(signed_qty)
    mkt_px = float(pos.market_price) if pos.market_price is not None else float(pos.avg_cost or 0)
    is_option = str(getattr(pos, "sec_type", "STK")).upper() == "OPT"
    if is_option:
        if signed_qty < 0:
            return None, False
        mkt_val = abs(float(pos.market_value)) if pos.market_value is not None else qty * mkt_px * 100.0
        return round(mkt_val, 2), True
    if not matching_stops or mkt_px <= 0:
        return None, False
    covered = sum(float(q) for q, _ in matching_stops)
    prices = [float(p) for _, p in matching_stops]
    worst_stop = min(prices) if signed_qty > 0 else max(prices)
    per_share = max(0.0, (mkt_px - worst_stop) if signed_qty > 0 else (worst_stop - mkt_px))
    covered_risk = round(per_share * min(qty, covered), 2)
    return covered_risk, covered >= qty


async def _resolve_spy_bars(db: Any, data: Any | None) -> list[dict[str, Any]]:
    spy_meta = await db.find_cached_us_stock("SPY")
    spy_conid = int(spy_meta["conid"]) if spy_meta else None
    if spy_conid is None and data is not None:
        try:
            spy_conid = await data.get_conid("SPY", sec_type="STK")
        except Exception:
            spy_conid = None
    if spy_conid is None:
        return []
    return await _load_cached_daily_series(db, spy_conid, data)


async def _account_nlv(adapter: Any) -> float | None:
    if not adapter.is_connected():
        return None
    try:
        snap = await adapter.entry_account_snapshot()
        nlv = snap.get("summary", {}).get("NetLiquidation", {}).get("value")
        return float(nlv) if nlv is not None else None
    except Exception:
        return None


async def _collect_position_inputs(db: Any, raw_positions: list[Any], stops_map: dict[tuple[int, str], list[tuple[Decimal, Decimal]]]) -> tuple[list[PositionInput], list[tuple[int, str]]]:
    inputs: list[PositionInput] = []
    stock_pairs: list[tuple[int, str]] = []
    for pos in raw_positions:
        is_opt = str(getattr(pos, "sec_type", "STK")).upper() == "OPT"
        sector, etf = await _sector_for_conid(db, int(pos.conid))
        req_side = "SELL" if float(pos.position) > 0 else "BUY"
        risk, protected = _position_risk_at_stop(pos, stops_map.get((int(pos.conid), req_side), []))
        mkt_val = float(pos.market_value) if pos.market_value is not None else float(pos.position) * float(pos.avg_cost or 0)
        inputs.append(PositionInput(
            conid=int(pos.conid), symbol=str(pos.symbol).upper(), sector=sector,
            sector_etf=etf, market_value=mkt_val, risk_at_stop=risk, protected=protected, is_option=is_opt,
        ))
        if not is_opt:
            stock_pairs.append((int(pos.conid), str(pos.symbol).upper()))
    return inputs, stock_pairs


async def build_portfolio_risk_snapshot(
    adapter: Any, db: Any, data: Any | None = None, *, include_matrix: bool = False, sector_threshold_pct: float = 30.0,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    recon = adapter.get_reconciliation() if adapter.is_connected() else None
    raw_positions = [p for p in getattr(recon, "positions", []) if p.position != 0]
    stops_by_conid = _stops_by_conid_and_side(getattr(recon, "open_orders", []))
    account_value = await _account_nlv(adapter)
    inputs, stock_pairs = await _collect_position_inputs(db, raw_positions, stops_by_conid)
    results = await asyncio.gather(
        *(_load_cached_daily_series(db, cid, data) for cid, _ in stock_pairs),
        _resolve_spy_bars(db, data),
    )
    bars_by_symbol = {sym: bars for (_, sym), bars in zip(stock_pairs, results[:-1]) if bars}
    if results[-1]:
        bars_by_symbol["SPY"] = results[-1]
    return await asyncio.to_thread(
        compute_portfolio_risk,
        inputs,
        bars_by_symbol,
        account_value=account_value,
        as_of=now.isoformat(),
        sector_threshold_pct=sector_threshold_pct,
        include_matrix=include_matrix,
    )


async def build_plan_correlation_warning(
    adapter: Any,
    db: Any,
    candidate_conid: int,
    data: Any | None = None,
    *,
    threshold: float = 0.75,
    direction: str = "long",
) -> dict[str, Any]:
    meta = await db.get_cached_contract_metadata(candidate_conid)
    candidate_sym = str((meta or {}).get("symbol") or candidate_conid).upper()
    recon = adapter.get_reconciliation() if adapter.is_connected() else None
    raw_positions = [
        p for p in getattr(recon, "positions", [])
        if p.position != 0 and str(getattr(p, "sec_type", "STK")).upper() != "OPT"
    ]
    held = [(int(p.conid), str(p.symbol).upper(), 1 if float(p.position) > 0 else -1) for p in raw_positions]
    all_pairs = [(candidate_conid, candidate_sym), *((cid, sym) for cid, sym, _ in held)]
    unique_pairs = list(dict.fromkeys(all_pairs))
    series = await asyncio.gather(*(_load_cached_daily_series(db, cid, data) for cid, _ in unique_pairs))
    bars_by_symbol = {sym: bars for (_, sym), bars in zip(unique_pairs, series) if bars}
    cand_dir = -1 if direction == "short" else 1
    return await asyncio.to_thread(
        compute_plan_correlation,
        candidate_conid,
        candidate_sym,
        held,
        bars_by_symbol,
        threshold=threshold,
        candidate_direction=cand_dir,
    )
