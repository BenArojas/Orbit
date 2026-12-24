"""Public market & technical context builder (strictly zero private account/order data)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from models.plan_engine import PlaybookSettings
from services.ideas_chart import history_or_empty
from services.plan_analysis import assemble_analysis, completed_bars
from services.plan_values import ET


def _sma(closes: list[float], period: int) -> float | None:
    if len(closes) < period or period <= 0:
        return None
    return round(sum(closes[-period:]) / period, 2)


def _adr_pct(bars: list[dict[str, Any]], window: int = 20) -> float | None:
    if len(bars) < window:
        return None
    ratios: list[float] = []
    for bar in bars[-window:]:
        hi, lo, cl = float(bar.get("h") or 0), float(bar.get("l") or 0), float(bar.get("c") or 0)
        if cl > 0 and hi >= lo > 0:
            ratios.append(((hi - lo) / cl) * 100.0)
    return round(sum(ratios) / len(ratios), 2) if len(ratios) == window else None


def _compact_playbooks(analysis: dict[str, Any] | None, playbook_id: str | None = None) -> list[dict[str, Any]]:
    if not isinstance(analysis, dict):
        return []
    out: list[dict[str, Any]] = []
    for pb in analysis.get("playbooks") or []:
        if not isinstance(pb, dict):
            continue
        pid = pb.get("id")
        if playbook_id and pid != playbook_id:
            continue
        rules = [
            {
                "rule": r.get("rule"),
                "observed": r.get("value"),
                "required": r.get("required"),
                "pass": r.get("pass"),
            }
            for r in (pb.get("rules") or [])
            if isinstance(r, dict)
        ]
        out.append({"id": pid, "match": pb.get("match"), "near_miss": bool(pb.get("near_miss")), "rules": rules})
    return out


def peek_public_ticker_context(symbol: str, *, adapter: Any) -> dict[str, Any] | None:
    """Non-blocking cache read of public discovery metrics for the active workspace symbol."""
    if adapter is None or not callable(getattr(adapter, "is_connected", None)) or not adapter.is_connected():
        return None
    svc = getattr(adapter, "_discovery_evidence", None)
    if svc is None:
        return None
    target = symbol.strip().upper()
    cached_ev = None
    for ev in reversed(list(getattr(svc, "_cache", {}).values())):
        if getattr(ev, "symbol", "").upper() == target:
            cached_ev = ev
            break
    if cached_ev is None:
        return None
    last_close = cached_ev.chart[-1].close if getattr(cached_ev, "chart", None) else None
    return {
        "symbol": target,
        "daily_as_of": cached_ev.daily_as_of,
        "last_completed_close": last_close,
        "sector_etf": cached_ev.sector_etf,
        "rs_percentile": cached_ev.rs_percentile,
        "avg_dollar_volume_20d": cached_ev.avg_dollar_volume_20d,
        "playbooks": _compact_playbooks(cached_ev.analysis),
    }


def _lookup_rs(rs: Any, conid: int, symbol: str) -> float | None:
    snap = rs.get_snapshot() if rs is not None and hasattr(rs, "get_snapshot") else None
    if not snap or getattr(snap, "status", None) != "available":
        return None
    for item in getattr(snap, "items", ()) or ():
        if getattr(item, "conid", None) == conid or str(getattr(item, "symbol", "")).upper() == symbol:
            pct = getattr(item, "published_percentile", None)
            return float(pct) if pct is not None else None
    return None


async def _earnings_days(db: Any, conid: int, now: datetime) -> int | None:
    if db is None or not hasattr(db, "get_cached_catalyst"):
        return None
    catalyst = await db.get_cached_catalyst(conid)
    today = now.astimezone(ET).date()
    if not catalyst or not catalyst.get("earnings_date") or catalyst.get("earnings_status") == "unavailable":
        return None
    try:
        return (date.fromisoformat(str(catalyst["earnings_date"])[:10]) - today).days
    except ValueError:
        return None


async def build_public_ticker_context(
    symbol: str, *, adapter: Any, data: Any, rs: Any = None, assessment: Any = None,
    db: Any = None, playbook_id: str | None = None,
) -> dict[str, Any]:
    """Read completed daily bars, SMAs, ADR, RS, posture, and playbook rules for an explicit symbol."""
    target = symbol.strip().upper()
    conid = await data.get_conid(target, sec_type="STK")
    meta = await adapter.contract_metadata(conid)
    if meta.get("symbol") != target or meta.get("currency") != "USD" or meta.get("secType") != "STK":
        raise ValueError("A unique USD stock is required")
    now = datetime.now(timezone.utc)
    history = await history_or_empty(data, conid, "3y", "1d", include_earliest=True)
    daily = completed_bars(history, now)
    closes = [float(b["c"]) for b in daily if b.get("c") is not None]
    posture_obj = assessment.peek_current_assessment() if assessment and hasattr(assessment, "peek_current_assessment") else None
    posture = getattr(posture_obj, "posture", None)
    rating = _lookup_rs(rs, conid, target)
    raw_settings = await db.get_setting("orbit.engine.playbooks") if db and hasattr(db, "get_setting") else None
    settings = PlaybookSettings.model_validate_json(raw_settings) if raw_settings else PlaybookSettings()
    ath = history.get("coverage", {}).get("ath_status", "unknown")
    analysis = assemble_analysis(
        conid, daily, [], [], ath_status=ath, posture=posture,
        rating=rating, params=settings.model_dump(), spread=None, catalyst=None,
    )
    return {
        "symbol": target, "status": "available" if daily else "partial",
        "daily_bars": len(daily), "daily_as_of": daily[-1]["date"] if daily else None,
        "last_close": round(closes[-1], 2) if closes else None,
        "sma_20": _sma(closes, 20), "sma_50": _sma(closes, 50), "sma_200": _sma(closes, 200),
        "adr_20d_pct": _adr_pct(daily, 20), "sector_etf": meta.get("sector_etf"),
        "rs_percentile": rating, "market_posture": posture,
        "earnings_days": await _earnings_days(db, conid, now),
        "playbooks": _compact_playbooks(analysis, playbook_id),
    }
