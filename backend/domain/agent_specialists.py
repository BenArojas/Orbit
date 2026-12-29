"""Pure domain logic for parallel specialist investigation scoring and card assembly."""
from __future__ import annotations

import json
import re
from typing import Any

from models.agent_rag import RagCitationItem
from models.agent_specialists import (
    PlaybookId,
    SpecialistFocus,
    SpecialistId,
    SpecialistInvestigationCard,
    SpecialistQueryInput,
    SpecialistSection,
    SpecialistSeverity,
    SpecialistVerdict,
)

_SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.]{0,9}$")
_VALID_PLAYBOOKS = frozenset({"lpb", "bo", "bor", "ath", "orb"})
_VALID_FOCUS = frozenset({"full", "catalysts", "risk"})
_SECTION_ORDER: dict[SpecialistId, int] = {
    "playbooks": 0,
    "catalysts": 1,
    "portfolio_risk": 2,
    "memory": 3,
}


def parse_specialist_args(raw_args: str) -> SpecialistQueryInput | None:
    """Parse and validate `run_specialist_investigation` tool JSON arguments."""
    try:
        parsed = json.loads(raw_args)
    except (TypeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None
    symbol = str(parsed.get("symbol") or "").strip().upper()
    if not _SYMBOL_RE.match(symbol):
        return None
    raw_pb = parsed.get("playbook_id")
    playbook_id: PlaybookId | None = raw_pb if isinstance(raw_pb, str) and raw_pb in _VALID_PLAYBOOKS else None
    raw_focus = parsed.get("focus")
    focus: SpecialistFocus = raw_focus if isinstance(raw_focus, str) and raw_focus in _VALID_FOCUS else "full"
    return SpecialistQueryInput(symbol=symbol, playbook_id=playbook_id, focus=focus)


def select_specialists(focus: SpecialistFocus) -> list[SpecialistId]:
    """Choose which parallel specialist branches to fan out for a given focus."""
    if focus == "catalysts":
        return ["catalysts", "playbooks", "memory"]
    if focus == "risk":
        return ["portfolio_risk", "catalysts", "memory"]
    return ["playbooks", "catalysts", "portfolio_risk", "memory"]


def score_playbook_section(payload: dict[str, Any] | None) -> SpecialistSection:
    """Project completed-bar playbook evaluation data into a specialist section."""
    if not isinstance(payload, dict) or payload.get("status") == "unavailable":
        return SpecialistSection(
            specialist="playbooks", label="Playbooks", severity="unavailable",
            headline="Playbook data unavailable",
            details=["Completed daily bars or playbook checks could not be verified."],
        )
    playbooks = payload.get("playbooks") if isinstance(payload.get("playbooks"), list) else []
    matches = [str(p.get("id", "")).upper() for p in playbooks if isinstance(p, dict) and p.get("match") is True]
    near = [str(p.get("id", "")).upper() for p in playbooks if isinstance(p, dict) and p.get("near_miss") is True]
    posture = payload.get("market_posture")
    rs = payload.get("rs_percentile")
    details: list[str] = []
    if posture:
        details.append(f"Market stance: {posture}")
    if isinstance(rs, (int, float)):
        details.append(f"Relative strength: {rs:.0f}th percentile")
    if matches:
        details.append(f"Matched playbooks: {', '.join(matches)}")
        sev: SpecialistSeverity = "warn" if posture == "defensive" else "clear"
        return SpecialistSection(
            specialist="playbooks", label="Playbooks", severity=sev,
            headline=f"{len(matches)} playbook match{'es' if len(matches) != 1 else ''} ({', '.join(matches[:2])})",
            details=details,
        )
    if near:
        details.append(f"Near-miss playbooks: {', '.join(near)}")
        return SpecialistSection(
            specialist="playbooks", label="Playbooks", severity="warn",
            headline=f"Near miss on {', '.join(near[:2])}",
            details=details,
        )
    details.append("No active playbook rules matched on the latest completed bar.")
    return SpecialistSection(
        specialist="playbooks", label="Playbooks", severity="info",
        headline="No active playbook match",
        details=details,
    )


def score_catalyst_section(snapshot: dict[str, Any] | None) -> SpecialistSection:
    """Project earnings, dividend, and 24h news data into a specialist section."""
    if not isinstance(snapshot, dict) or snapshot.get("source") == "unavailable":
        return SpecialistSection(
            specialist="catalysts", label="Catalysts", severity="unavailable",
            headline="Catalyst data unavailable",
            details=["No cached or live earnings/news catalyst record found."],
        )
    days_e = snapshot.get("days_to_earnings")
    earn_date = snapshot.get("earnings_date")
    news_24h = snapshot.get("recent_news_count_24h")
    headline_txt = snapshot.get("latest_headline")
    details: list[str] = []
    severity: SpecialistSeverity = "clear"
    headline = "No near-term earnings conflict"
    if isinstance(days_e, int) and 0 <= days_e <= 5:
        severity = "risk" if days_e <= 2 else "warn"
        headline = f"Earnings in {days_e} day{'s' if days_e != 1 else ''}"
        details.append(f"Scheduled earnings: {earn_date or 'upcoming'} (gap risk can bypass stops).")
    elif earn_date:
        details.append(f"Next earnings: {earn_date}" + (f" ({days_e}d)" if isinstance(days_e, int) else ""))
    if snapshot.get("ex_dividend_date"):
        details.append(f"Ex-dividend date: {snapshot['ex_dividend_date']}")
    if isinstance(news_24h, int) and news_24h > 0:
        details.append(f"{news_24h} headline{'s' if news_24h != 1 else ''} in last 24h")
        if headline_txt:
            details.append(f"Latest: {str(headline_txt)[:120]}")
        if severity == "clear":
            severity = "info"
            headline = f"{news_24h} recent 24h headline{'s' if news_24h != 1 else ''}"
    if not details:
        details.append("No scheduled earnings or news alerts within the active window.")
    return SpecialistSection(
        specialist="catalysts", label="Catalysts", severity=severity, headline=headline, details=details,
    )


def score_portfolio_risk_section(
    symbol: str,
    *,
    share_positions: bool,
    positions: list[dict[str, Any]] | None,
) -> SpecialistSection:
    """Project opt-in open holdings into a privacy-respecting risk section."""
    if not share_positions:
        return SpecialistSection(
            specialist="portfolio_risk", label="Portfolio Risk", severity="private",
            headline="Positions kept private",
            details=["Enable position sharing in Agent Settings to include open-exposure checks."],
            privacy_gated=True,
        )
    if positions is None:
        return SpecialistSection(
            specialist="portfolio_risk", label="Portfolio Risk", severity="unavailable",
            headline="Broker holdings unavailable",
            details=["Connect IB Gateway / TWS to verify current open positions."],
        )
    same_name = [p for p in positions if str(p.get("symbol", "")).upper() == symbol]
    total = len(positions)
    details: list[str] = [f"Open positions tracked: {total}"]
    if same_name:
        details.append(f"Already holding {symbol}; adding increases single-name concentration.")
        return SpecialistSection(
            specialist="portfolio_risk", label="Portfolio Risk", severity="risk",
            headline=f"Already holding {symbol}", details=details,
        )
    if total >= 6:
        details.append("Managing 6+ concurrent positions increases correlation and attention load.")
        return SpecialistSection(
            specialist="portfolio_risk", label="Portfolio Risk", severity="warn",
            headline=f"{total} concurrent positions open", details=details,
        )
    return SpecialistSection(
        specialist="portfolio_risk", label="Portfolio Risk", severity="clear",
        headline=f"No {symbol} overlap ({total} open)", details=details,
    )


def score_memory_section(
    *,
    memory_level: int,
    citations: list[RagCitationItem],
    behavioral_checks: list[dict[str, Any]],
) -> SpecialistSection:
    """Project local RAG citations and behavioral stats into a specialist section."""
    if memory_level == 0:
        return SpecialistSection(
            specialist="memory", label="Trade Memory", severity="private",
            headline="Memory sharing off",
            details=["Switch to Level 1 or 2 in Agent Settings to search past trades and debriefs."],
            privacy_gated=True,
        )
    details: list[str] = []
    severity: SpecialistSeverity = "info" if citations else "clear"
    for chk in behavioral_checks[:2]:
        title = str(chk.get("title") or "").strip()
        detail = str(chk.get("detail") or "").strip()
        if title:
            details.append(f"{title}: {detail}" if detail else title)
        if chk.get("severity") == "risk":
            severity = "risk"
        elif chk.get("severity") == "warn" and severity != "risk":
            severity = "warn"
    if citations:
        details.append(f"Found {len(citations)} relevant local record{'s' if len(citations) != 1 else ''}.")
        headline = f"{len(citations)} past record{'s' if len(citations) != 1 else ''} cited"
        if severity in ("warn", "risk") and behavioral_checks:
            headline = str(behavioral_checks[0].get("title") or headline)
    elif details:
        headline = str(behavioral_checks[0].get("title") or "Behavioral history noted")
    else:
        headline = "No prior history red flags"
        details.append("No matching past trade notes or negative behavioral streaks found.")
    return SpecialistSection(
        specialist="memory", label="Trade Memory", severity=severity, headline=headline, details=details,
    )


def aggregate_verdict(sections: list[SpecialistSection]) -> tuple[SpecialistVerdict, str]:
    """Compute overall deterministic verdict and 1-sentence summary from specialist sections."""
    severities = [s.severity for s in sections]
    risk_labels = [s.label for s in sections if s.severity == "risk"]
    warn_labels = [s.label for s in sections if s.severity == "warn"]
    missing_count = sum(1 for sev in severities if sev in ("unavailable", "private"))
    if risk_labels:
        return "high_risk", f"High risk flagged by {', '.join(risk_labels)}."
    if warn_labels:
        return "caution", f"Caution noted by {', '.join(warn_labels)}."
    if missing_count == len(sections) or missing_count >= 2:
        return "partial", "Partial check — some local or broker sources were private or unavailable."
    return "clear", "No immediate red flags across verified local specialists."


def build_specialist_card(
    *,
    card_id: str,
    query: SpecialistQueryInput,
    sections: list[SpecialistSection],
    citations: list[RagCitationItem],
    shared_positions: bool,
    used_memory: bool,
    as_of: str | None = None,
) -> SpecialistInvestigationCard:
    """Assemble the ordered, validated `SpecialistInvestigationCard`."""
    ordered = sorted(sections, key=lambda s: _SECTION_ORDER.get(s.specialist, 99))
    verdict, summary = aggregate_verdict(ordered)
    avail_count = sum(1 for s in ordered if s.severity not in ("unavailable", "private"))
    status: Any = "available" if avail_count == len(ordered) else ("partial" if avail_count > 0 else "unavailable")
    return SpecialistInvestigationCard(
        id=card_id,
        symbol=query.symbol,
        playbook_id=query.playbook_id,
        status=status,
        verdict=verdict,
        summary=summary,
        sections=ordered,
        citations=citations if used_memory else [],
        shared_positions=shared_positions,
        used_memory=used_memory,
        as_of=as_of,
    )


def build_specialist_model_payload(card: SpecialistInvestigationCard) -> dict[str, Any]:
    """Return a compact, privacy-sanitized payload for the LLM follow-up narration."""
    safe_sections = [
        {
            "specialist": s.specialist,
            "severity": s.severity,
            "headline": s.headline,
            "details": [] if s.privacy_gated else s.details[:3],
        }
        for s in card.sections
    ]
    safe_citations = [
        {"ref": c.ref, "source_kind": c.source_kind, "title": c.title, "as_of": c.as_of, "excerpt": c.excerpt}
        for c in card.citations
    ]
    return {
        "symbol": card.symbol,
        "verdict": card.verdict,
        "summary": card.summary,
        "sections": safe_sections,
        "citations": safe_citations,
        "instruction": (
            "Synthesize these verified specialist findings concisely in plain English. "
            "Cite supporting memory facts with [1], [2] when present. Never place orders or invent numbers."
        ),
    }
