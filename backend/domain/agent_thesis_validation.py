"""Pure validation and deterministic fallback extraction for freeform thesis notes."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from models.agent_thesis import ParsedThesis

_SYMBOL_RE = re.compile(r"\b([A-Z][A-Z0-9.]{0,9})\b")
_ACCOUNT_RE = re.compile(r"^(?:D?[UF]|I)\d{5,}$")
_STOPWORDS = frozenset({
    "A", "I", "IF", "IN", "IS", "IT", "ON", "OR", "AT", "TO", "UP", "BY", "VS",
    "SMA", "EMA", "ATR", "ADR", "VWAP", "ETF", "ATH", "ORB", "LPB", "BOR", "RS",
    "RTH", "USD", "IBKR", "TWS", "STOP", "RISK", "LONG", "CALL", "PUT", "BUY",
    "DAY", "WEEK", "HIGH", "LOW", "OPEN", "CLOSE", "SWING", "PLAN",
})
_RISK_RE = re.compile(r"\brisk(?:ing)?\s*:?\s*\$?(\d+(?:\.\d{1,2})?)\b|\$(\d+(?:\.\d{1,2})?)\s*risk\b", re.I)
_ENTRY_RE = re.compile(r"\b(?:entry|enter|above|over|reclaims?|break(?:out)?(?:\s+of)?)\s+\$?(\d+(?:\.\d{1,4})?)\b", re.I)
_STOP_RE = re.compile(r"\b(?:stop|invalid(?:ation)?|below|under)\s+((?:\$?\d+(?:\.\d{1,4})?)|(?:\d{1,3}\s*d(?:ay)?\s*(?:sma|ema)))\b", re.I)


def valid_symbol(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    sym = raw.strip().upper()
    if not sym or sym in _STOPWORDS or _ACCOUNT_RE.fullmatch(sym):
        return None
    return sym if re.fullmatch(r"[A-Z][A-Z0-9.]{0,9}", sym) else None


def normalize_money_str(raw: Any) -> str | None:
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip().removeprefix("$").strip()
    try:
        val = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if not val.is_finite() or val <= 0 or val > Decimal("1000000"):
        return None
    return f"{val:.2f}".rstrip("0").rstrip(".") if "." in f"{val:.2f}" else str(val)


def _detect_horizon(notes: str) -> str | None:
    lowered = notes.lower()
    if any(tok in lowered for tok in ("intraday", "day trade", "just today", "today only", "opening range", "orb")):
        return "intraday"
    if any(tok in lowered for tok in ("swing", "multi-day", "several days", "weeks", "pullback", "50d", "50-day")):
        return "swing"
    return None


def _missing_pieces(symbol: str | None, risk: str | None, entry: str | None, stop: str | None) -> list[str]:
    missing: list[str] = []
    if not symbol:
        missing.append("Add the stock ticker you want to evaluate.")
    if not risk:
        missing.append("Specify your dollar risk budget for sizing.")
    if not stop:
        missing.append("Define what price or moving average invalidates the thesis.")
    if not entry:
        missing.append("Note the trigger or entry price that confirms your thesis.")
    return missing


def extract_local_thesis(notes: str, default_risk: str | None = None) -> ParsedThesis:
    candidates = [m.group(1) for m in _SYMBOL_RE.finditer(notes)]
    symbol = next((s for s in candidates if valid_symbol(s)), None)
    risk_match = _RISK_RE.search(notes)
    raw_risk = (risk_match.group(1) or risk_match.group(2)) if risk_match else default_risk
    risk = normalize_money_str(raw_risk)
    horizon = _detect_horizon(notes)
    entry_match = _ENTRY_RE.search(notes)
    stop_match = _STOP_RE.search(notes)
    entry = f"${entry_match.group(1)}" if entry_match else None
    stop = stop_match.group(1).strip() if stop_match else None
    return ParsedThesis(
        status="local_fallback",
        symbol=symbol,
        horizon=horizon,  # type: ignore[arg-type]
        risk_budget=risk,
        entry_idea=entry,
        invalidation_idea=stop,
        missing_pieces=_missing_pieces(symbol, risk, entry, stop),
    )


def sanitize_parsed_thesis(raw: dict[str, Any], notes: str, default_risk: str | None = None) -> ParsedThesis:
    fallback = extract_local_thesis(notes, default_risk)
    symbol = valid_symbol(raw.get("symbol")) or fallback.symbol
    raw_horizon = raw.get("horizon")
    horizon = raw_horizon if raw_horizon in ("intraday", "swing") else fallback.horizon
    risk = normalize_money_str(raw.get("risk_budget")) or fallback.risk_budget
    entry = str(raw["entry_idea"]).strip()[:80] if isinstance(raw.get("entry_idea"), str) and raw["entry_idea"].strip() else fallback.entry_idea
    stop = str(raw["invalidation_idea"]).strip()[:80] if isinstance(raw.get("invalidation_idea"), str) and raw["invalidation_idea"].strip() else fallback.invalidation_idea
    warnings = [
        str(w).strip()[:160]
        for w in (raw.get("warnings") or [])
        if isinstance(w, str) and w.strip()
    ][:3]
    return ParsedThesis(
        status="parsed",
        symbol=symbol,
        horizon=horizon,  # type: ignore[arg-type]
        risk_budget=risk,
        entry_idea=entry,
        invalidation_idea=stop,
        missing_pieces=_missing_pieces(symbol, risk, entry, stop),
        warnings=warnings,
    )
