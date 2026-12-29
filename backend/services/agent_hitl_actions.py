"""Local-only HITL proposal and commit helpers (never submits broker orders)."""
from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import uuid4

from exceptions import IBKRError
from models.agent_hitl import (
    AlertDirection,
    DraftHorizon,
    HitlAlertCard,
    HitlAlertEdits,
    HitlDraftCard,
    HitlDraftEdits,
)
from models.agent_thesis import SetupDraftRequest
from models.plan_engine import PlanDraft
from services.agent_setup_draft import build_setup_draft
from services.plan_engine import PlanEngine

_SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.]{0,9}$")
_VALID_DIRECTIONS = frozenset({"crosses_above", "crosses_below"})
_VALID_HORIZONS = frozenset({"intraday", "swing"})
_VALID_PLAYBOOKS = frozenset({"lpb", "bo", "bor", "ath", "orb"})


def _normalize_symbol(symbol: str) -> str:
    clean = str(symbol or "").strip().upper()
    if not _SYMBOL_RE.match(clean):
        raise ValueError(f"Invalid ticker symbol: {symbol!r}.")
    return clean


def _validate_alert_price(raw_price: Any) -> float:
    if isinstance(raw_price, bool):
        raise ValueError("Alert price must be a positive finite number.")
    try:
        value = float(raw_price)
    except (TypeError, ValueError) as exc:
        raise ValueError("Alert price must be a positive finite number.") from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError("Alert price must be a positive finite number.")
    return value


def _validate_direction(direction: Any) -> AlertDirection:
    if direction not in _VALID_DIRECTIONS:
        raise ValueError(f"Invalid alert direction: {direction!r}.")
    return direction


def _default_alert_name(
    symbol: str, direction: AlertDirection, price: float, note: str | None,
) -> str:
    if note and note.strip():
        return note.strip()[:120]
    side = "above" if direction == "crosses_above" else "below"
    return f"{symbol} {side} ${price:.2f}"


def _parse_decimal(raw: Any, label: str) -> Decimal:
    if isinstance(raw, bool) or raw is None:
        raise ValueError(f"{label} must be a positive finite number.")
    text = str(raw).strip()
    if not text:
        raise ValueError(f"{label} must be a positive finite number.")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"{label} must be a positive finite number.") from exc
    if not value.is_finite() or value <= 0:
        raise ValueError(f"{label} must be a positive finite number.")
    return value


def _parse_optional_decimal(raw: Any, label: str) -> Decimal | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    return _parse_decimal(raw, label)


def _coerce_playbook(raw: str | None) -> str | None:
    return raw if raw in _VALID_PLAYBOOKS else None


async def _resolve_conid(symbol: str, reads: Any, db: Any) -> int | None:
    if reads is not None and hasattr(reads, "stock"):
        try:
            conid, _ = await reads.stock(symbol)
            if isinstance(conid, int) and not isinstance(conid, bool) and conid > 0:
                return conid
        except (IBKRError, ValueError, TimeoutError, KeyError, AttributeError, TypeError):
            pass
    if db is not None and hasattr(db, "get_cached_conid"):
        try:
            row = await db.get_cached_conid(symbol, "STK")
            conid = row.get("conid") if isinstance(row, dict) else None
            if isinstance(conid, int) and not isinstance(conid, bool) and conid > 0:
                return conid
        except (ValueError, KeyError, AttributeError, TypeError):
            pass
    return None


async def _refresh_stream_alerts(scanner: Any) -> None:
    import logging
    import sqlite3

    stream = getattr(scanner, "stream_alerts", None)
    refresh = getattr(stream, "refresh_rules", None)
    if callable(refresh):
        try:
            await refresh()
        except (RuntimeError, ValueError, TypeError, OSError, TimeoutError, sqlite3.Error) as exc:
            logging.getLogger(__name__).warning("Failed to refresh stream alerts after save: %s", exc)


def _unavailable_alert(
    card_id: str, thread_id: str, symbol: str, direction: AlertDirection,
    price: float | None, error: str,
) -> HitlAlertCard:
    return HitlAlertCard(
        id=card_id,
        thread_id=thread_id,
        state="unavailable",
        symbol=symbol,
        name=f"{symbol or 'Alert'} unavailable",
        price=price,
        direction=direction,
        error_message=error,
    )


def _unavailable_draft(
    card_id: str, thread_id: str, symbol: str, horizon: DraftHorizon,
    error: str, conid: int | None = None,
) -> HitlDraftCard:
    return HitlDraftCard(
        id=card_id,
        thread_id=thread_id,
        state="unavailable",
        symbol=symbol,
        conid=conid,
        horizon=horizon,
        error_message=error,
    )


async def prepare_price_alert_proposal(
    *,
    card_id: str,
    thread_id: str,
    symbol: str,
    price: float,
    direction: AlertDirection,
    note: str | None,
    reads: Any,
    db: Any,
) -> HitlAlertCard:
    clean_symbol = str(symbol or "").strip().upper()
    safe_dir: AlertDirection = direction if direction in _VALID_DIRECTIONS else "crosses_above"
    try:
        clean_symbol = _normalize_symbol(clean_symbol)
        valid_price = _validate_alert_price(price)
        valid_dir = _validate_direction(direction)
    except ValueError as exc:
        return _unavailable_alert(card_id, thread_id, clean_symbol, safe_dir, None, str(exc))
    conid = await _resolve_conid(clean_symbol, reads, db)
    if conid is None:
        return _unavailable_alert(
            card_id, thread_id, clean_symbol, valid_dir, valid_price,
            f"Could not resolve a verified stock contract for {clean_symbol}.",
        )
    name = _default_alert_name(clean_symbol, valid_dir, valid_price, note)
    return HitlAlertCard(
        id=card_id, thread_id=thread_id, state="pending_confirm",
        symbol=clean_symbol, conid=conid, name=name, price=valid_price, direction=valid_dir,
    )


def _merge_alert_edits(
    card: HitlAlertCard, edits: HitlAlertEdits | None,
) -> tuple[str, float, AlertDirection]:
    if card.conid is None or card.conid <= 0:
        raise ValueError("Alert contract ID (conid) is missing.")
    raw_name = edits.name if edits and edits.name is not None else card.name
    name = (raw_name or "").strip()
    if not name or len(name) > 120:
        raise ValueError("Alert name must be between 1 and 120 characters.")
    raw_price = edits.price if edits and edits.price is not None else card.price
    price = _validate_alert_price(raw_price)
    raw_dir = edits.direction if edits and edits.direction is not None else card.direction
    direction = _validate_direction(raw_dir)
    return name, price, direction


async def commit_price_alert(
    *,
    card: HitlAlertCard,
    edits: HitlAlertEdits | None,
    db: Any,
    scanner: Any = None,
) -> HitlAlertCard:
    name, price, direction = _merge_alert_edits(card, edits)
    rule_id = await db.create_trigger_rule(
        name=name,
        watchlist_name=None,
        conid=card.conid,
        symbol=card.symbol,
        template_id=None,
        ibkr_mirror_target=None,
        timeframe="1D",
        scan_interval_seconds=300,
        enabled=True,
        conditions=[{"indicator": "close", "condition": direction, "threshold": float(price)}],
    )
    await _refresh_stream_alerts(scanner)
    return card.model_copy(update={
        "name": name,
        "price": float(price),
        "direction": direction,
        "state": "confirmed",
        "saved_rule_id": rule_id,
        "error_message": None,
    })


async def _build_sized_proposal(
    conid: int,
    horizon: DraftHorizon,
    budget: Decimal | None,
    playbook_id: str | None,
    reads: Any,
    db: Any,
    adapter: Any,
) -> tuple[PlanDraft, dict, Decimal]:
    engine = PlanEngine(db, adapter)
    req = SetupDraftRequest(
        conid=conid,
        playbook_id=_coerce_playbook(playbook_id),  # type: ignore[arg-type]
        risk_budget=budget,
    )
    resp = await build_setup_draft(req, reads=reads, engine=engine, adapter=adapter)
    policy = await engine.settings()
    draft, sizing = resp.draft, resp.sizing
    if draft.horizon != horizon:
        draft = draft.model_copy(update={"horizon": horizon})
        sizing = (await engine.size_draft(draft))["sizing"]
    return draft, sizing, policy.max_risk


def _to_draft_card(
    card_id: str, thread_id: str, symbol: str, conid: int,
    draft: PlanDraft, sizing: dict, max_risk: Decimal,
) -> HitlDraftCard:
    return HitlDraftCard(
        id=card_id,
        thread_id=thread_id,
        state="pending_confirm",
        symbol=symbol,
        conid=conid,
        horizon=draft.horizon,
        playbook=draft.playbook,
        risk_budget=str(draft.risk_budget),
        trigger=str(draft.trigger) if draft.trigger is not None else None,
        entry=str(draft.entry),
        stop=str(draft.stop) if draft.stop is not None else None,
        targets=[str(t) for t in draft.targets],
        quantity=sizing.get("quantity"),
        planned_risk=str(sizing.get("planned_risk")) if sizing.get("planned_risk") is not None else None,
        max_risk=str(max_risk),
    )


async def prepare_plan_draft_proposal(
    *,
    card_id: str,
    thread_id: str,
    symbol: str,
    horizon: DraftHorizon,
    risk_budget: float | str | None,
    playbook_id: str | None,
    reads: Any,
    db: Any,
    adapter: Any,
) -> HitlDraftCard:
    clean_symbol = str(symbol or "").strip().upper()
    safe_horizon: DraftHorizon = horizon if horizon in _VALID_HORIZONS else "swing"
    try:
        clean_symbol = _normalize_symbol(clean_symbol)
        if horizon not in _VALID_HORIZONS:
            raise ValueError(f"Invalid draft horizon: {horizon!r}.")
        budget = _parse_optional_decimal(risk_budget, "risk_budget")
    except ValueError as exc:
        return _unavailable_draft(card_id, thread_id, clean_symbol, safe_horizon, str(exc))
    conid = await _resolve_conid(clean_symbol, reads, db)
    if conid is None:
        return _unavailable_draft(
            card_id, thread_id, clean_symbol, safe_horizon,
            f"Could not resolve a verified stock contract for {clean_symbol}.",
        )
    try:
        draft, sizing, max_risk = await _build_sized_proposal(
            conid, safe_horizon, budget, playbook_id, reads, db, adapter,
        )
    except (IBKRError, ValueError, TimeoutError, KeyError, AttributeError) as exc:
        msg = str(exc) or "Market data unavailable for draft sizing."
        return _unavailable_draft(card_id, thread_id, clean_symbol, safe_horizon, msg, conid=conid)
    return _to_draft_card(card_id, thread_id, clean_symbol, conid, draft, sizing, max_risk)


def _merge_draft_edits(card: HitlDraftCard, edits: HitlDraftEdits | None) -> PlanDraft:
    if card.conid is None or card.conid <= 0:
        raise ValueError("Draft contract ID (conid) is missing.")
    horizon = edits.horizon if edits and edits.horizon is not None else card.horizon
    if horizon not in _VALID_HORIZONS:
        raise ValueError(f"Invalid draft horizon: {horizon!r}.")
    budget = _parse_decimal(
        edits.risk_budget if edits and edits.risk_budget is not None else card.risk_budget,
        "risk_budget",
    )
    raw_trigger = edits.trigger if edits and edits.trigger is not None else card.trigger
    trigger = _parse_optional_decimal(raw_trigger, "trigger")
    entry = _parse_decimal(
        edits.entry if edits and edits.entry is not None else card.entry, "entry",
    )
    stop = _parse_decimal(
        edits.stop if edits and edits.stop is not None else card.stop, "stop",
    )
    if stop >= entry:
        raise ValueError("Stop price must be below entry price.")
    raw_targets = edits.targets if edits and edits.targets is not None else card.targets
    if not raw_targets or len(raw_targets) > 2:
        raise ValueError("Provide 1 or 2 positive target prices.")
    targets = [_parse_decimal(t, f"target[{i}]") for i, t in enumerate(raw_targets)]
    return PlanDraft(
        conid=card.conid,
        horizon=horizon,
        risk_budget=budget,
        trigger=trigger,
        entry=entry,
        stop=stop,
        targets=targets,
        playbook=_coerce_playbook(card.playbook),  # type: ignore[arg-type]
    )


async def commit_plan_draft(
    *,
    card: HitlDraftCard,
    edits: HitlDraftEdits | None,
    db: Any,
    adapter: Any,
) -> HitlDraftCard:
    try:
        draft = _merge_draft_edits(card, edits)
        engine = PlanEngine(db, adapter)
        policy = await engine.settings()
        if draft.risk_budget > policy.max_risk:
            raise ValueError(f"Risk budget exceeds maximum risk guardrail ({policy.max_risk}).")
        sized = await engine.size_draft(draft)
        sizing = sized.get("sizing") or {}
        quantity = int(sizing.get("quantity") or 0)
        if quantity < 1:
            raise ValueError("Risk budget cannot fund at least 1 share at these levels.")
    except (IBKRError, ValueError, TimeoutError, KeyError, AttributeError) as exc:
        raise ValueError(str(exc) or "Could not size plan draft.") from exc
    plan_id = str(uuid4())
    await db.save_engine_plans_atomic([(plan_id, None, draft.model_dump(mode="json"))])
    return card.model_copy(update={
        "horizon": draft.horizon,
        "risk_budget": str(draft.risk_budget),
        "trigger": str(draft.trigger) if draft.trigger is not None else None,
        "entry": str(draft.entry),
        "stop": str(draft.stop) if draft.stop is not None else None,
        "targets": [str(t) for t in draft.targets],
        "quantity": quantity,
        "planned_risk": str(sizing.get("planned_risk")) if sizing.get("planned_risk") is not None else None,
        "max_risk": str(policy.max_risk),
        "state": "confirmed",
        "saved_plan_id": plan_id,
        "error_message": None,
    })
