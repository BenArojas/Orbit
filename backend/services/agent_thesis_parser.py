"""LLM-assisted freeform thesis parser with deterministic local fallback and earnings check."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from typing import Any

from domain.agent_thesis_validation import extract_local_thesis, sanitize_parsed_thesis
from models.agent_thesis import ParsedThesis, ThesisParseRequest
from services.agent_keychain import KeychainUnavailable
from services.agent_privacy import load_settings
from services.agent_provider import ProviderUnavailable
from services.plan_values import ET


def _unwrap_json_object(text: str) -> dict[str, Any] | None:
    stripped = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(\{.*\})\s*```", stripped, re.DOTALL)
    candidate = fenced.group(1) if fenced else stripped
    try:
        parsed = json.loads(candidate)
    except (ValueError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


async def _append_earnings_warning(db: Any, parsed: ParsedThesis) -> ParsedThesis:
    if db is None or not parsed.symbol:
        return parsed
    cached = await db.find_cached_us_stock(parsed.symbol) if hasattr(db, "find_cached_us_stock") else None
    conid = int((cached or {}).get("conid") or 0)
    if conid <= 0 and hasattr(db, "get_cached_conid"):
        hit = await db.get_cached_conid(parsed.symbol, "STK")
        conid = int((hit or {}).get("conid") or 0) if isinstance(hit, dict) else int(hit or 0)
    if conid <= 0 or not hasattr(db, "get_cached_catalyst"):
        return parsed
    catalyst = await db.get_cached_catalyst(conid)
    if not catalyst or not catalyst.get("earnings_date") or catalyst.get("earnings_status") == "unavailable":
        return parsed
    today = datetime.now(timezone.utc).astimezone(ET).date()
    try:
        days = (date.fromisoformat(str(catalyst["earnings_date"])[:10]) - today).days
    except ValueError:
        return parsed
    if 0 <= days <= 5:
        msg = f"{parsed.symbol} reports earnings in {days} day{'s' if days != 1 else ''} ({catalyst['earnings_date']})."
        if msg not in parsed.warnings:
            return parsed.model_copy(update={"warnings": [msg, *parsed.warnings][:3]})
    return parsed


async def parse_thesis_notes(state: Any, db: Any, request: ThesisParseRequest) -> ParsedThesis:
    default_risk = str(request.default_risk_budget) if request.default_risk_budget is not None else None
    fallback = extract_local_thesis(request.notes, default_risk)
    settings = await load_settings(db)
    connection = settings.connection
    if request.connection is not None and request.connection != connection:
        return await _append_earnings_warning(db, fallback)
    try:
        key = await state.agent_keys[connection.provider].load()
        if not key or (await load_settings(db)).connection != connection:
            return await _append_earnings_warning(db, fallback)
        clean_notes = request.notes.replace(key, "[redacted]")
        result = await state.agent_provider.run(
            "thesis_parse",
            {"input": f"Trader thesis notes:\n{clean_notes}"},
            key=key,
            connection=connection,
        )
        raw = _unwrap_json_object(result.text)
        parsed = sanitize_parsed_thesis(raw, clean_notes, default_risk) if raw else fallback
    except (KeychainUnavailable, ProviderUnavailable, TimeoutError, RuntimeError):
        parsed = fallback
    return await _append_earnings_warning(db, parsed)
