"""Deterministic Setup -> PlanEngine-sized stock draft builder (never saves or submits orders)."""
from __future__ import annotations

from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from typing import Any

from models.agent_thesis import SetupDraftRequest, SetupDraftResponse
from models.plan_engine import PlanDraft
from services.agent_thesis_context import read_history


def _snap(value: Decimal, tick: Decimal, rounding) -> Decimal:
    if tick <= 0:
        raise ValueError("Invalid contract tick increment.")
    return (value / tick).to_integral_value(rounding=rounding) * tick


def _registry_anchor(adapter: Any, conid: int, playbook_id: str | None) -> tuple[Decimal | None, str | None]:
    reg = getattr(getattr(adapter, "_discovery_evidence", None), "comparisons", None)
    if reg is None:
        return None, playbook_id
    ref = reg._active_row_ref.get(conid)
    rec = reg._rows.get(ref) if ref else None
    if rec is None:
        return None, playbook_id
    chosen = playbook_id
    obs = next((p for p in rec.setup_playbooks if p.playbook_id == chosen and p.level), None)
    if obs is None:
        obs = next((p for p in rec.setup_playbooks if p.level), None)
    if obs is None or obs.level is None:
        return None, chosen
    return Decimal(str(round(obs.level, 4))), chosen or obs.playbook_id


async def _derive_levels(
    reads: Any, adapter: Any, conid: int, playbook_id: str | None, tick: Decimal, now,
) -> tuple[Decimal, Decimal, Decimal, str, str | None]:
    anchor, resolved_pb = _registry_anchor(adapter, conid, playbook_id)
    horizon = "intraday" if resolved_pb == "orb" else "swing"
    daily = await read_history(reads.data, conid, "3m", "1d")
    recent = [row for row in daily[-20:] if row.get("h") and row.get("l")]
    if anchor is None:
        if not recent:
            raise ValueError("Completed daily bar history is unavailable for sizing.")
        anchor = max(Decimal(str(row["h"])) for row in recent[-15:])
    trigger = _snap(anchor + tick, tick, ROUND_CEILING)
    entry = _snap(trigger + tick, tick, ROUND_CEILING)
    if recent and horizon == "swing":
        swing_low = min(Decimal(str(row["l"])) for row in recent[-10:])
        floor_stop = entry * Decimal("0.93")
        raw_stop = max(swing_low, floor_stop)
        if raw_stop >= trigger:
            raw_stop = entry * Decimal("0.965")
    else:
        pct = Decimal("0.985") if horizon == "intraday" else Decimal("0.965")
        raw_stop = entry * pct
    stop = _snap(raw_stop, tick, ROUND_FLOOR)
    if stop <= 0 or stop >= trigger:
        raise ValueError("Could not derive a valid protective stop below entry.")
    return trigger, entry, stop, horizon, resolved_pb


async def build_setup_draft(
    request: SetupDraftRequest, *, reads: Any, engine: Any, adapter: Any, db: Any,
) -> SetupDraftResponse:
    if adapter is None or not adapter.is_connected():
        raise ValueError("Connect IBKR to size a setup draft.")
    meta = await reads.adapter.contract_metadata(request.conid)
    symbol = str((meta or {}).get("symbol") or "").upper()
    if not symbol or meta.get("secType") != "STK" or meta.get("currency") != "USD":
        raise ValueError("A verified USD stock contract is required.")
    tick = Decimal(str(meta.get("min_tick") or "0.01"))
    policy = await engine.settings()
    budget = request.risk_budget or min(policy.max_risk, Decimal("250.00"))
    if budget > policy.max_risk:
        raise ValueError("Requested risk budget exceeds your maximum risk guardrail.")
    trigger, entry, stop, horizon, resolved_pb = await _derive_levels(
        reads, adapter, request.conid, request.playbook_id, tick, engine.now(),
    )
    risk = entry - stop
    targets = [_snap(entry + risk, tick, ROUND_CEILING), _snap(entry + Decimal("2") * risk, tick, ROUND_CEILING)]
    draft = PlanDraft(
        conid=request.conid,
        horizon=horizon,  # type: ignore[arg-type]
        risk_budget=budget,
        trigger=trigger,
        entry=entry,
        stop=stop,
        targets=targets,
        playbook=resolved_pb if resolved_pb in {"lpb", "bo", "bor", "ath", "orb"} else None,
    )
    sized = await engine.size_draft(draft)
    return SetupDraftResponse(symbol=symbol, conid=request.conid, draft=draft, sizing=sized["sizing"])
