"""Pure projection helpers turning Orbit trades, debriefs, and playbooks into redacted RAG chunks."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from models.agent_rag import RagChunk, RagSourceKind

_ACCOUNT_ID_RE = re.compile(r"\b(?:D?[UF]|I)\d{5,}\b", re.IGNORECASE)
_USD_AMOUNT_RE = re.compile(r"[+-]?\$[0-9][0-9,]*(?:\.[0-9]+)?")
_MAX_CHUNK_CHARS = 650
_CHUNK_OVERLAP = 80


def redact_rag_text(text: str, *, include_usd: bool = True) -> str:
    """Strip broker account identifiers, optional USD figures, and normalize whitespace."""
    cleaned = _ACCOUNT_ID_RE.sub("[account]", text or "")
    if not include_usd:
        cleaned = _USD_AMOUNT_RE.sub("[usd]", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def content_hash(text: str) -> str:
    """Return a deterministic SHA-256 digest for incremental RAG sync."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_text_chunks(text: str, *, max_chars: int = _MAX_CHUNK_CHARS, overlap: int = _CHUNK_OVERLAP) -> list[str]:
    """Split long text into bounded overlapping segments without cutting mid-word when avoidable."""
    clean = redact_rag_text(text)
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + max_chars)
        if end < len(clean):
            split_at = clean.rfind(" ", start + max_chars // 2, end)
            if split_at > start:
                end = split_at
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(clean):
            break
        start = max(end - overlap, start + 1)
    return chunks


def _make_chunks(
    *,
    source_kind: RagSourceKind,
    source_id: str,
    title: str,
    body: str,
    symbol: str | None = None,
    playbook: str | None = None,
    as_of: str | None = None,
) -> list[RagChunk]:
    clean_title = redact_rag_text(title)
    parts = split_text_chunks(body)
    out: list[RagChunk] = []
    for idx, part in enumerate(parts):
        combined = f"{clean_title}\n{part}"
        out.append(RagChunk(
            chunk_id=f"{source_kind}:{source_id}:{idx}",
            source_kind=source_kind,
            source_id=source_id,
            title=clean_title,
            symbol=symbol.upper() if symbol else None,
            playbook=playbook.lower() if playbook else None,
            as_of=as_of[:10] if as_of else None,
            content=part,
            content_hash=content_hash(combined),
        ))
    return out


def _format_trade_body(trade: dict[str, Any], *, include_usd: bool) -> str:
    journal = trade.get("journal") or {}
    tags = ", ".join(str(t) for t in (journal.get("tags") or []) if t)
    parts = [
        f"Trade {trade.get('symbol') or 'UNKNOWN'} {trade.get('direction') or 'long'} "
        f"{trade.get('instrument') or 'stock'} ({trade.get('status') or 'unknown'}).",
        f"Playbook: {trade.get('playbook') or 'unclassified'}.",
    ]
    if trade.get("realized_r") is not None:
        parts.append(f"Realized R: {trade['realized_r']}R.")
    if include_usd and trade.get("net_realized_usd") is not None:
        parts.append(f"Net PnL: ${trade['net_realized_usd']}.")
    if trade.get("discipline"):
        parts.append(f"Discipline: {trade['discipline']}.")
    if trade.get("time_of_day"):
        parts.append(f"Session bucket: {trade['time_of_day']}.")
    if journal.get("market_posture"):
        parts.append(f"Market posture: {journal['market_posture']}.")
    if tags:
        parts.append(f"Tags: {tags}.")
    if journal.get("notes"):
        parts.append(f"Journal notes: {journal['notes']}")
    return " ".join(parts)


def chunks_from_trades(trades: list[dict[str, Any]], *, include_usd: bool = False) -> list[RagChunk]:
    """Project Review trades and their journal notes into RAG chunks."""
    chunks: list[RagChunk] = []
    for trade in trades:
        plan_id = str(trade.get("plan_id") or "").strip()
        if not plan_id:
            continue
        symbol = str(trade.get("symbol") or "").strip().upper() or None
        playbook = str(trade.get("playbook") or "unclassified").strip()
        as_of = str(trade.get("closed_at") or trade.get("opened_at") or "")[:10] or None
        title = f"{symbol or 'Trade'} {playbook.upper()} ({as_of or trade.get('status') or 'open'})"
        chunks.extend(_make_chunks(
            source_kind="trade",
            source_id=plan_id,
            title=title,
            body=_format_trade_body(trade, include_usd=include_usd),
            symbol=symbol,
            playbook=playbook,
            as_of=as_of,
        ))
    return chunks


def chunks_from_debriefs(debriefs: list[dict[str, Any]], *, include_usd: bool = False) -> list[RagChunk]:
    """Project durable EOD debrief rows into RAG chunks."""
    chunks: list[RagChunk] = []
    for row in debriefs:
        session_date = str(row.get("session_date") or "").strip()
        if not session_date:
            continue
        metrics = row.get("metrics") or {}
        checks = row.get("checks") or []
        parts = [
            f"End-of-Day debrief for {session_date}.",
            f"Closed trades: {metrics.get('closed_trades', 0)}, open overnight: {metrics.get('overnight_open_plans', 0)}.",
            f"Followed plan: {metrics.get('followed_plan_count', 0)}, deviated: {metrics.get('deviated_count', 0)}.",
        ]
        if metrics.get("average_r") is not None:
            parts.append(f"Average R: {metrics['average_r']}R.")
        if include_usd and metrics.get("net_realized_usd") is not None:
            parts.append(f"Net realized: ${metrics['net_realized_usd']}.")
        for chk in checks:
            if isinstance(chk, dict) and chk.get("title"):
                parts.append(f"Check ({chk.get('category', 'note')}): {chk['title']} — {chk.get('detail', '')}")
        if row.get("content"):
            summary_text = redact_rag_text(str(row["content"]), include_usd=include_usd)
            parts.append(f"Coaching summary: {summary_text}")
        chunks.extend(_make_chunks(
            source_kind="debrief",
            source_id=session_date,
            title=f"EOD Debrief · {session_date}",
            body=" ".join(parts),
            as_of=session_date,
        ))
    return chunks


def _playbook_rules_summary(raw_settings: Any) -> list[tuple[str, str]]:
    if not isinstance(raw_settings, dict):
        return []
    items: list[tuple[str, str]] = []
    for key, val in sorted(raw_settings.items()):
        if isinstance(val, dict):
            compact = ", ".join(f"{k}={v}" for k, v in sorted(val.items()) if v is not None)
            items.append((str(key), compact))
    return items


def chunks_from_playbooks(
    active_settings_json: str | None,
    presets: list[dict[str, Any]],
) -> list[RagChunk]:
    """Project active playbook settings and custom playbook presets into RAG chunks."""
    chunks: list[RagChunk] = []
    if active_settings_json:
        try:
            parsed = json.loads(active_settings_json)
        except (TypeError, ValueError):
            parsed = None
        for pb_id, summary in _playbook_rules_summary(parsed):
            if summary:
                chunks.extend(_make_chunks(
                    source_kind="playbook",
                    source_id=pb_id,
                    title=f"Active Playbook · {pb_id.upper()}",
                    body=f"Active Orbit playbook {pb_id.upper()} parameters: {summary}.",
                    playbook=pb_id,
                ))
    for preset in presets:
        preset_id = str(preset.get("id") or "").strip()
        name = str(preset.get("name") or "").strip()
        if not preset_id or not name:
            continue
        desc = str(preset.get("description") or "").strip()
        rules = "; ".join(f"{k}: {v}" for k, v in _playbook_rules_summary(preset.get("settings")))
        body = f"Playbook preset '{name}'. {desc} Parameters: {rules}".strip()
        as_of = str(preset.get("updated_at") or "")[:10] or None
        chunks.extend(_make_chunks(
            source_kind="playbook",
            source_id=preset_id,
            title=f"Playbook Preset · {name}",
            body=body,
            as_of=as_of,
        ))
    return chunks
