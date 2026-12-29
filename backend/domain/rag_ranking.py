"""Pure retrieval ranking helpers: FTS5 query builder, RRF fusion, Polars cosine fallback, and grading."""
from __future__ import annotations

import math
import re
import struct
from typing import Any

import polars as pl

from models.agent_rag import RagCitationItem, RagCitationTarget, RagRelevance

_TOKEN_RE = re.compile(r"[A-Za-z0-9_.]{2,32}")
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "what", "when",
    "where", "how", "why", "did", "was", "were", "are", "have", "has",
    "had", "about", "into", "over", "under", "your", "our", "their", "my",
})


def build_fts_query(raw_query: str) -> str:
    """Turn free-form user text into a safe SQLite FTS5 MATCH expression."""
    tokens = [tok.lower() for tok in _TOKEN_RE.findall(raw_query or "")]
    filtered = [tok for tok in tokens if tok not in _STOPWORDS]
    chosen = filtered or tokens
    unique = list(dict.fromkeys(chosen))[:10]
    if not unique:
        return ""
    escaped = [f'"{tok.replace(chr(34), "")}"*' for tok in unique]
    return " OR ".join(escaped)


def pack_vector_f32(values: list[float]) -> bytes:
    """Serialize a float vector into compact little-endian float32 bytes."""
    return struct.pack(f"<{len(values)}f", *values)


def unpack_vector_f32(blob: bytes) -> list[float]:
    """Deserialize little-endian float32 bytes back into a Python float list."""
    count = len(blob) // 4
    return list(struct.unpack(f"<{count}f", blob)) if count > 0 else []


def polars_cosine_top_k(
    query_vec: list[float],
    rows: list[tuple[str, bytes]],
    *,
    limit: int = 12,
) -> list[tuple[str, float]]:
    """Rank `(chunk_id, f32_blob)` rows by cosine similarity using Polars."""
    if not query_vec or not rows:
        return []
    q_norm = math.sqrt(sum(v * v for v in query_vec))
    if q_norm <= 0.0:
        return []
    dim = len(query_vec)
    scored: list[tuple[str, float]] = []
    for chunk_id, blob in rows:
        vec = unpack_vector_f32(blob)
        if len(vec) != dim:
            continue
        dot = sum(a * b for a, b in zip(query_vec, vec))
        v_norm = math.sqrt(sum(b * b for b in vec))
        if v_norm > 0.0:
            scored.append((chunk_id, dot / (q_norm * v_norm)))
    if not scored:
        return []
    df = pl.DataFrame(scored, schema=["chunk_id", "score"], orient="row")
    top = df.sort("score", descending=True).head(limit)
    return [(str(r["chunk_id"]), float(r["score"])) for r in top.iter_rows(named=True)]


def reciprocal_rank_fusion(
    fts_ids: list[str],
    vec_ids: list[str],
    *,
    k: int = 60,
    limit: int = 8,
) -> list[tuple[str, float]]:
    """Fuse FTS5 and vector candidate rankings via Reciprocal Rank Fusion."""
    scores: dict[str, float] = {}
    for rank, cid in enumerate(fts_ids, start=1):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    for rank, cid in enumerate(vec_ids, start=1):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return ranked[:limit]


def grade_candidates(
    query: str,
    candidates: list[dict[str, Any]],
    *,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Deterministically grade candidate chunks for lexical/semantic grounding."""
    q_terms = {tok.lower() for tok in _TOKEN_RE.findall(query or "") if tok.lower() not in _STOPWORDS}
    graded: list[dict[str, Any]] = []
    for item in candidates:
        haystack = f"{item.get('title', '')} {item.get('content', '')} {item.get('symbol') or ''} {item.get('playbook') or ''}".lower()
        overlap = sum(1 for term in q_terms if term in haystack)
        vec_sim = float(item.get("vec_similarity") or 0.0)
        fts_hit = bool(item.get("fts_hit"))
        if not fts_hit and vec_sim < 0.25 and overlap == 0:
            continue
        relevance: RagRelevance = (
            "high"
            if (fts_hit and overlap >= 1) or vec_sim >= 0.45 or overlap >= 2
            else "medium"
        )
        graded.append({**item, "relevance": relevance})
        if len(graded) >= limit:
            break
    return graded


def truncate_excerpt(text: str, max_chars: int = 240) -> str:
    """Produce a crisp single-line excerpt for a citation card."""
    clean = " ".join((text or "").split())
    if len(clean) <= max_chars:
        return clean
    cut = clean.rfind(" ", 0, max_chars - 1)
    return (clean[:cut] if cut > max_chars // 2 else clean[: max_chars - 1]).rstrip() + "…"


def build_citation_items(graded: list[dict[str, Any]]) -> list[RagCitationItem]:
    """Project graded chunk dicts into typed `RagCitationItem` objects."""
    items: list[RagCitationItem] = []
    for ref, row in enumerate(graded, start=1):
        kind = row["source_kind"]
        source_id = str(row["source_id"])
        target = RagCitationTarget(
            kind=kind,
            source_id=source_id,
            symbol=row.get("symbol"),
            session_date=source_id if kind == "debrief" else row.get("as_of"),
            playbook_id=source_id if kind == "playbook" else row.get("playbook"),
        )
        items.append(RagCitationItem(
            ref=ref,
            chunk_id=str(row["chunk_id"]),
            source_kind=kind,
            title=str(row["title"]),
            symbol=row.get("symbol"),
            as_of=row.get("as_of"),
            excerpt=truncate_excerpt(str(row.get("content") or "")),
            relevance=row.get("relevance", "medium"),
            target=target,
        ))
    return items
