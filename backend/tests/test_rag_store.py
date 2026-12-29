"""Unit tests for RAG chunking, FTS5 + sqlite-vec, Polars BLOB fallback, and debrief persistence."""
from __future__ import annotations

import pytest

from domain.rag_chunking import chunks_from_debriefs, chunks_from_playbooks, chunks_from_trades, redact_rag_text
from services.db import DatabaseService
from services.rag_store import RagStore


def test_redact_rag_text_strips_account_ids():
    cleaned = redact_rag_text("Traded NVDA on DU1234567 and U9988776 with tight stop.")
    assert "DU1234567" not in cleaned
    assert "U9988776" not in cleaned
    assert "[account]" in cleaned


def test_chunking_excludes_usd_by_default():
    trade = {
        "plan_id": "plan-1",
        "symbol": "NVDA",
        "direction": "long",
        "instrument": "stock",
        "status": "closed",
        "playbook": "lpb",
        "realized_r": "2.1",
        "net_realized_usd": "840.00",
        "discipline": "followed_plan",
        "closed_at": "2026-12-18T20:00:00+00:00",
        "journal": {"tags": ["leader"], "notes": "Clean pullback to 20 SMA.", "market_posture": "healthy"},
    }
    redacted = chunks_from_trades([trade], include_usd=False)
    assert len(redacted) == 1
    assert "840.00" not in redacted[0].content
    assert "2.1R" in redacted[0].content
    with_usd = chunks_from_trades([trade], include_usd=True)
    assert "$840.00" in with_usd[0].content


@pytest.mark.asyncio
async def test_rag_store_fts_and_sqlite_vec_hybrid_search():
    store = RagStore(":memory:", dim=4, enable_vec=True)
    await store.open()
    try:
        chunks = [
            *chunks_from_debriefs([{
                "session_date": "2026-12-18",
                "metrics": {"closed_trades": 2, "followed_plan_count": 2, "deviated_count": 0},
                "checks": [],
                "content": "Disciplined session avoiding extended breakout chases in defensive tape.",
            }]),
            *chunks_from_playbooks('{"lpb": {"min_rs": 85}}', [{
                "id": "pb_1", "name": "Leader Pullback", "description": "Buy leaders pulling back to 20 SMA.",
                "settings": {"lpb": {"min_rs": 85}}, "updated_at": "2026-12-10T10:00:00Z",
            }]),
        ]
        changed, removed = await store.sync_chunks(chunks)
        assert len(changed) == len(chunks)
        assert removed == 0

        # Second sync with identical chunks is a no-op.
        changed2, removed2 = await store.sync_chunks(chunks)
        assert changed2 == []
        assert removed2 == 0

        await store.upsert_embeddings([
            (chunks[0].chunk_id, chunks[0].content_hash, [1.0, 0.0, 0.0, 0.0]),
            (chunks[1].chunk_id, chunks[1].content_hash, [0.0, 1.0, 0.0, 0.0]),
        ])
        hits, backend = await store.search(query="breakout chases defensive", query_vector=[0.95, 0.05, 0.0, 0.0], limit=5)
        assert backend in {"sqlite_vec", "polars_blob"}
        assert hits and hits[0]["source_kind"] == "debrief"
        assert hits[0]["source_id"] == "2026-12-18"
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_rag_store_polars_blob_fallback():
    store = RagStore(":memory:", dim=4, enable_vec=False)
    await store.open()
    try:
        chunks = chunks_from_playbooks(None, [{
            "id": "pb_breakout", "name": "Tight Breakout", "description": "Pivot above multi-week base on volume.",
            "settings": {"bo": {"min_vol_ratio": 1.5}}, "updated_at": "2026-12-12T09:00:00Z",
        }])
        await store.sync_chunks(chunks)
        await store.upsert_embeddings([(chunks[0].chunk_id, chunks[0].content_hash, [0.0, 0.0, 1.0, 0.0])])
        hits, backend = await store.search(query="unrelated semantic probe", query_vector=[0.0, 0.0, 0.99, 0.05], limit=3)
        assert backend == "polars_blob"
        assert len(hits) == 1
        assert hits[0]["source_id"] == "pb_breakout"
        assert hits[0]["vec_similarity"] > 0.95
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_agent_debriefs_migration_and_upsert():
    db = DatabaseService(":memory:")
    await db.initialize()
    try:
        saved = await db.upsert_agent_debrief(
            account_hash="acct-hash-1",
            session_date="2026-12-19",
            status="answered",
            content="Solid execution on NVDA; skipped late chase.",
            metrics={"closed_trades": 1, "net_realized_usd": "250.00"},
            checks=[{"severity": "info", "category": "discipline", "title": "Clean", "detail": "Followed plan"}],
        )
        assert saved["session_date"] == "2026-12-19"
        rows = await db.list_agent_debriefs(account_hash="acct-hash-1")
        assert len(rows) == 1
        assert rows[0]["content"] == "Solid execution on NVDA; skipped late chase."
        assert rows[0]["metrics"]["closed_trades"] == 1
    finally:
        await db.close()
