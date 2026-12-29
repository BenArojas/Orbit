"""Pure projection helpers for AgentDock dynamic inline cards and progress events."""
from __future__ import annotations

import json
import math
import re
from typing import Any

from models.agent_inline_cards import (
    AgentInlineCard,
    AgentStreamProgress,
    CardStatus,
    InlineToolName,
    MarketQuoteCard,
    PlaybookCardItem,
    PlaybookEvaluationCard,
    PlaybookRuleCheck,
    ProgressState,
    TickerTechnicalsCard,
)

_SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.]{0,9}$")
_VALID_STATUSES = frozenset({"available", "partial", "unavailable"})
_PROGRESS_COPY: dict[InlineToolName, tuple[str, str, str]] = {
    "market_quote": ("Fetching", "Fetched", "quote"),
    "ticker_technicals": ("Reading", "Read", "technicals"),
    "playbook_evaluation": ("Checking", "Checked", "playbooks"),
    "propose_price_alert": ("Preparing", "Prepared", "alert"),
    "propose_plan_draft": ("Sizing", "Sized", "plan draft"),
    "start_thesis_builder": ("Analyzing", "Analyzed", "thesis"),
    "search_trading_memory": ("Searching", "Searched", "trading memory"),
    "analyze_review_sql": ("Analyzing", "Analyzed", "Review analytics"),
    "run_specialist_investigation": ("Investigating", "Investigated", "setup specialists"),
}


def _normalize_symbol(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip().upper()
    return candidate if _SYMBOL_RE.match(candidate) else None


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return None


def _as_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _as_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _as_rule_scalar(value: Any) -> str | float | int | bool | None:
    if isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    return None


def _resolve_status(payload: dict[str, Any], has_data: bool) -> CardStatus:
    raw = payload.get("status")
    if isinstance(raw, str) and raw in _VALID_STATUSES:
        return raw  # type: ignore[return-value]
    return "available" if has_data else "unavailable"


def parse_tool_symbol(raw_args: str) -> str:
    """Safely extract and validate an uppercase ticker symbol from JSON tool arguments."""
    try:
        parsed = json.loads(raw_args)
    except (TypeError, ValueError):
        return "UNKNOWN"
    if not isinstance(parsed, dict):
        return "UNKNOWN"
    return _normalize_symbol(parsed.get("symbol")) or "UNKNOWN"


def build_tool_progress(
    index: int,
    tool_name: str,
    symbol: str,
    state: ProgressState,
) -> AgentStreamProgress | None:
    """Build a deterministic progress event for supported inline-card tools."""
    copy = _PROGRESS_COPY.get(tool_name)  # type: ignore[arg-type]
    if copy is None:
        return None
    clean_symbol = _normalize_symbol(symbol) or "UNKNOWN"
    running_verb, done_verb, noun = copy
    verb = running_verb if state == "running" else done_verb
    target = f" {clean_symbol} " if clean_symbol != "UNKNOWN" else " "
    ellipsis = "…" if state == "running" else ""
    return AgentStreamProgress(
        id=f"tool-{index}-{tool_name}-{clean_symbol}",
        tool=tool_name,  # type: ignore[arg-type]
        symbol=clean_symbol,
        label=f"{verb}{target}{noun}{ellipsis}",
        state=state,
    )


def _build_market_quote_card(
    card_id: str,
    symbol: str,
    payload: dict[str, Any],
) -> MarketQuoteCard:
    bid = _as_float(payload.get("bid"))
    ask = _as_float(payload.get("ask"))
    market_data_type = _as_str(payload.get("market_data_type"))
    freshness = _as_str(payload.get("freshness"))
    has_data = any(v is not None for v in (bid, ask, market_data_type, freshness))
    return MarketQuoteCard(
        id=card_id,
        symbol=symbol,
        status=_resolve_status(payload, has_data),
        bid=bid,
        ask=ask,
        market_data_type=market_data_type,
        entry_data_eligible=payload.get("entry_data_eligible") is True,
        freshness=freshness,
    )


def _build_ticker_technicals_card(
    card_id: str,
    symbol: str,
    payload: dict[str, Any],
) -> TickerTechnicalsCard:
    fields: dict[str, Any] = {
        "daily_as_of": _as_str(payload.get("daily_as_of")),
        "last_close": _as_float(payload.get("last_close")),
        "sma_20": _as_float(payload.get("sma_20")),
        "sma_50": _as_float(payload.get("sma_50")),
        "sma_200": _as_float(payload.get("sma_200")),
        "adr_20d_pct": _as_float(payload.get("adr_20d_pct")),
        "sector_etf": _as_str(payload.get("sector_etf")),
        "rs_percentile": _as_float(payload.get("rs_percentile")),
        "market_posture": _as_str(payload.get("market_posture")),
        "earnings_days": _as_int(payload.get("earnings_days")),
    }
    has_data = any(v is not None for v in fields.values())
    return TickerTechnicalsCard(
        id=card_id,
        symbol=symbol,
        status=_resolve_status(payload, has_data),
        **fields,
    )


def _build_playbook_rule(raw: Any) -> PlaybookRuleCheck | None:
    if not isinstance(raw, dict):
        return None
    rule_name = _as_str(raw.get("rule"))
    if rule_name is None:
        return None
    passed_raw = raw["pass"] if "pass" in raw else raw.get("passed")
    return PlaybookRuleCheck(
        rule=rule_name,
        observed=_as_rule_scalar(raw.get("observed")),
        required=_as_rule_scalar(raw.get("required")),
        passed=_as_bool(passed_raw),
    )


def _build_playbook_item(raw: Any) -> PlaybookCardItem | None:
    if not isinstance(raw, dict):
        return None
    item_id = _as_str(raw.get("id"))
    if item_id is None:
        return None
    raw_rules = raw.get("rules")
    rules = (
        [check for entry in raw_rules if (check := _build_playbook_rule(entry)) is not None]
        if isinstance(raw_rules, list)
        else []
    )
    return PlaybookCardItem(
        id=item_id,
        match=_as_bool(raw.get("match")),
        near_miss=raw.get("near_miss") is True,
        rules=rules,
    )


def _build_playbook_evaluation_card(
    card_id: str,
    symbol: str,
    payload: dict[str, Any],
) -> PlaybookEvaluationCard:
    daily_as_of = _as_str(payload.get("daily_as_of"))
    market_posture = _as_str(payload.get("market_posture"))
    rs_percentile = _as_float(payload.get("rs_percentile"))
    raw_playbooks = payload.get("playbooks")
    playbooks = (
        [item for entry in raw_playbooks if (item := _build_playbook_item(entry)) is not None]
        if isinstance(raw_playbooks, list)
        else []
    )
    has_data = any(v is not None for v in (daily_as_of, market_posture, rs_percentile)) or bool(playbooks)
    return PlaybookEvaluationCard(
        id=card_id,
        symbol=symbol,
        status=_resolve_status(payload, has_data),
        daily_as_of=daily_as_of,
        market_posture=market_posture,
        rs_percentile=rs_percentile,
        playbooks=playbooks,
    )


def build_inline_card(
    index: int,
    tool_name: str,
    symbol: str,
    payload: Any,
) -> AgentInlineCard | None:
    """Project a tool payload into a typed inline card without fabricating missing values."""
    if tool_name not in _PROGRESS_COPY:
        return None
    safe_payload = payload if isinstance(payload, dict) else {}
    resolved_symbol = _normalize_symbol(safe_payload.get("symbol")) or _normalize_symbol(symbol) or "UNKNOWN"
    card_id = f"card-{index}-{tool_name}-{resolved_symbol}"
    if tool_name == "market_quote":
        return _build_market_quote_card(card_id, resolved_symbol, safe_payload)
    if tool_name == "ticker_technicals":
        return _build_ticker_technicals_card(card_id, resolved_symbol, safe_payload)
    return _build_playbook_evaluation_card(card_id, resolved_symbol, safe_payload)
