"""Local-only action helpers for the conversational thesis-to-plan builder."""
from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import uuid4

from domain.agent_thesis_validation import extract_local_thesis
from exceptions import IBKRError
from models.agent_thesis import ParsedThesis, ThesisAlternative, ThesisInput, ThesisParseRequest
from models.agent_thesis_builder import (
    ThesisAlternativeName,
    ThesisAlternativeSummary,
    ThesisBuilderCard,
    ThesisMarketSummary,
)
from models.plan_engine import PlanDraft
from services.agent_thesis_parser import parse_thesis_notes
from services.agent_thesis_plans import propose
from services.plan_engine import PlanEngine

_SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.]{0,9}$")
_VALID_HORIZONS = frozenset({"intraday", "swing"})
_MAX_NOTES_LENGTH = 2400


def _normalize_symbol(raw: str | None) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().upper()
    return cleaned if _SYMBOL_RE.fullmatch(cleaned) else None


def _normalize_horizon(raw: str | None) -> Literal["intraday", "swing"] | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().lower()
    if cleaned in _VALID_HORIZONS:
        return cleaned  # type: ignore[return-value]
    return None


def _parse_positive_decimal(raw: Any) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip().removeprefix("$").strip().replace(",", "")
    if not text:
        return None
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or value <= 0:
        return None
    return value


def _format_decimal(value: Decimal) -> str:
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _required_missing_pieces(
    symbol: str | None,
    horizon: str | None,
    risk_budget: str | None,
) -> list[str]:
    missing: list[str] = []
    if not symbol:
        missing.append("Add the stock ticker you want to evaluate.")
    if not horizon:
        missing.append("Choose a horizon: intraday or swing.")
    if not risk_budget:
        missing.append("Specify your dollar risk budget for sizing.")
    return missing


def _build_parse_request(
    clean_notes: str,
    explicit_risk: Decimal | None,
    connection: Any,
) -> ThesisParseRequest:
    if explicit_risk is not None:
        try:
            return ThesisParseRequest(
                notes=clean_notes,
                default_risk_budget=explicit_risk,
                connection=connection,
            )
        except ValueError:
            pass
    return ThesisParseRequest(notes=clean_notes, default_risk_budget=None, connection=connection)


async def _parse_notes_safely(
    clean_notes: str,
    explicit_risk: Decimal | None,
    state: Any,
    db: Any,
    connection: Any,
) -> ParsedThesis:
    if not clean_notes:
        default_risk = _format_decimal(explicit_risk) if explicit_risk is not None else None
        return extract_local_thesis("", default_risk)
    request = _build_parse_request(clean_notes, explicit_risk, connection)
    return await parse_thesis_notes(state, db, request)


async def parse_conversational_thesis(
    *,
    card_id: str,
    thread_id: str,
    notes: str,
    symbol: str | None,
    horizon: str | None,
    risk_budget: float | str | None,
    state: Any,
    db: Any,
    connection: Any = None,
) -> tuple[ThesisBuilderCard, bool]:
    clean_notes = (notes or "").strip()[:_MAX_NOTES_LENGTH]
    explicit_symbol = _normalize_symbol(symbol)
    explicit_horizon = _normalize_horizon(horizon)
    explicit_risk = _parse_positive_decimal(risk_budget)
    parsed = await _parse_notes_safely(clean_notes, explicit_risk, state, db, connection)

    resolved_symbol = explicit_symbol or _normalize_symbol(parsed.symbol)
    resolved_horizon = explicit_horizon or _normalize_horizon(parsed.horizon)
    parsed_risk = _parse_positive_decimal(parsed.risk_budget)
    resolved_risk_dec = explicit_risk if explicit_risk is not None else parsed_risk
    resolved_risk = _format_decimal(resolved_risk_dec) if resolved_risk_dec is not None else None

    missing = _required_missing_pieces(resolved_symbol, resolved_horizon, resolved_risk)
    card = ThesisBuilderCard(
        id=card_id,
        thread_id=thread_id,
        state="needs_input",
        notes=clean_notes,
        symbol=resolved_symbol,
        horizon=resolved_horizon,
        risk_budget=resolved_risk,
        entry_idea=parsed.entry_idea,
        invalidation_idea=parsed.invalidation_idea,
        missing_pieces=missing,
        warnings=list(parsed.warnings),
    )
    return card, bool(resolved_symbol and resolved_horizon and resolved_risk)


def _build_thesis_input(card: ThesisBuilderCard) -> ThesisInput:
    symbol = _normalize_symbol(card.symbol)
    horizon = _normalize_horizon(card.horizon)
    risk = _parse_positive_decimal(card.risk_budget)
    if not symbol or not horizon or risk is None:
        raise ValueError("Ticker, horizon, and a positive dollar risk budget are required.")
    return ThesisInput(symbol=symbol, horizon=horizon, risk_budget=risk)


def _project_market(market: dict[str, Any]) -> ThesisMarketSummary:
    quote = market.get("quote") if isinstance(market.get("quote"), dict) else {}
    raw_type = quote.get("market_data_type")
    return ThesisMarketSummary(
        bid=_to_float(quote.get("bid")),
        ask=_to_float(quote.get("ask")),
        market_data_type=str(raw_type) if raw_type is not None else None,
        entry_data_eligible=bool(quote.get("entry_data_eligible", False)),
        typical_move=market.get("typical_move"),
        max_risk=market.get("max_risk"),
        daily_loss_limit=market.get("daily_loss_limit"),
    )


def _project_alternative(alt: ThesisAlternative) -> ThesisAlternativeSummary:
    if alt.draft is None:
        return ThesisAlternativeSummary(name=alt.name, available=False, reason=alt.reason)
    sizing = alt.sizing if isinstance(alt.sizing, dict) else {}
    draft = alt.draft
    instrument: Literal["stock", "option"] | None = (
        draft.instrument if draft.instrument in ("stock", "option") else None
    )
    qty = sizing.get("quantity")
    planned = sizing.get("planned_risk")
    return ThesisAlternativeSummary(
        name=alt.name,
        available=True,
        instrument=instrument,
        contract=alt.contract,
        quantity=qty if isinstance(qty, int) and not isinstance(qty, bool) else None,
        entry=str(draft.entry),
        trigger=str(draft.trigger) if draft.trigger is not None else None,
        stop=str(draft.stop) if draft.stop is not None else None,
        targets=[str(target) for target in draft.targets],
        planned_risk=str(planned) if planned is not None else None,
        reason=alt.reason,
    )


async def build_thesis_alternatives_card(
    *,
    card: ThesisBuilderCard,
    reads: Any,
    db: Any,
    adapter: Any,
) -> tuple[ThesisBuilderCard, dict[str, dict[str, Any]]]:
    try:
        thesis_input = _build_thesis_input(card)
        proposal = await propose(reads, PlanEngine(db, adapter), thesis_input)
        drafts_by_name = {
            alt.name: alt.draft.model_dump(mode="json")
            for alt in proposal.alternatives
            if alt.draft is not None
        }
        if not drafts_by_name:
            raise ValueError(
                "No alternatives could be built from current verified market data. "
                "Adjust your risk budget or ticker and try again."
            )
        updated = card.model_copy(
            update={
                "state": "select_alternatives",
                "market": _project_market(proposal.market),
                "alternatives": [_project_alternative(alt) for alt in proposal.alternatives],
                "error_message": None,
            }
        )
        return updated, drafts_by_name
    except (IBKRError, ValueError, TimeoutError, KeyError, AttributeError) as exc:
        raise ValueError(str(exc) or "Market data unavailable for thesis alternatives.") from exc


def _dedupe_selected_names(
    selected_names: list[ThesisAlternativeName],
    drafts_by_name: dict[str, dict[str, Any]],
) -> list[ThesisAlternativeName]:
    selected: list[ThesisAlternativeName] = []
    for name in selected_names:
        if name not in selected:
            selected.append(name)
    if not selected:
        raise ValueError("Select at least one plan alternative to save.")
    missing = [name for name in selected if name not in drafts_by_name]
    if missing:
        raise ValueError(f"Selected alternative unavailable: {', '.join(missing)}.")
    return selected


async def save_selected_thesis_drafts(
    *,
    card: ThesisBuilderCard,
    drafts_by_name: dict[str, dict[str, Any]],
    selected_names: list[ThesisAlternativeName],
    db: Any,
) -> ThesisBuilderCard:
    selected = _dedupe_selected_names(selected_names, drafts_by_name)
    rows = [
        (str(uuid4()), PlanDraft.model_validate(drafts_by_name[name]))
        for name in selected
    ]
    policy = await db.guardrails_policy() if hasattr(db, "guardrails_policy") else None
    max_risk = getattr(policy, "max_risk", None)
    if max_risk is not None:
        for _, draft in rows:
            if draft.risk_budget > max_risk:
                raise ValueError(
                    f"Risk budget (${draft.risk_budget}) exceeds your current max risk guardrail (${max_risk})."
                )
    await db.save_engine_plans_atomic(
        [(pid, None, draft.model_dump(mode="json")) for pid, draft in rows]
    )
    return card.model_copy(
        update={
            "state": "confirmed",
            "saved_plan_ids": [pid for pid, _ in rows],
            "saved_names": selected,
            "interrupt_id": None,
            "error_message": None,
        }
    )
