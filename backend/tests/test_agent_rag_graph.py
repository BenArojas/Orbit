"""Tests for standalone LangGraph retrieve -> grade -> cite RAG workflow."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from services.agent_rag_graph import stream_rag_search
from services.db import DatabaseService
from services.rag_embeddings import RagEmbeddingClient
from services.rag_indexer import RagLazyIndexer
from services.rag_store import RagStore


class _StubEmbeddings(RagEmbeddingClient):
    def __init__(self, *, fail: bool = False) -> None:
        super().__init__(dim=4)
        self.fail = fail
        self.calls: list[list[str]] = []

    async def embed_texts(self, texts, *, provider, key):
        self.calls.append(list(texts))
        if self.fail:
            return None
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


async def _seeded_state(*, fail_embeddings: bool = False):
    db = DatabaseService(":memory:")
    await db.initialize()
    await db.upsert_agent_debrief(
        account_hash="acct-1",
        session_date="2026-12-18",
        status="answered",
        content="Avoided chasing extended NVDA breakouts during defensive market posture.",
        metrics={"closed_trades": 2, "followed_plan_count": 2, "deviated_count": 0},
        checks=[],
    )
    await db.create_playbook_preset(
        name="Defensive LPB",
        description="Only take A+ leaders pulling back to the 20 SMA with high relative strength.",
        settings={"lpb": {"min_rs": 90}},
    )
    store = RagStore(":memory:", dim=4, enable_vec=False)
    await store.open()
    embeddings = _StubEmbeddings(fail=fail_embeddings)
    indexer = RagLazyIndexer(store, embeddings)
    state = SimpleNamespace(rag_store=store, rag_embeddings=embeddings, rag_indexer=indexer)
    return db, state, store, embeddings


@pytest.mark.asyncio
async def test_rag_graph_retrieve_grade_cite_emits_card_and_citations():
    db, state, store, embeddings = await _seeded_state(fail_embeddings=False)
    try:
        args = json.dumps({"query": "NVDA breakouts defensive posture", "source_kinds": None, "symbol": None, "playbook_id": None, "limit": 5})
        events = []
        async for kind, val in stream_rag_search(
            state=state, db=db, raw_args=args, memory_level=1, index=0, provider="openai", key="sk-test",
        ):
            events.append((kind, val))

        chunks = [v for k, v in events if k == "chunk"]
        results = [v for k, v in events if k == "result"]
        assert any(c.type == "progress" and c.progress.state == "running" for c in chunks)
        assert any(c.type == "progress" and c.progress.state == "done" for c in chunks)
        cards = [c.card for c in chunks if c.type == "card" and c.card is not None]
        assert len(cards) == 1
        assert cards[0].kind == "rag_citations"
        assert cards[0].status == "available"
        assert cards[0].citations[0].source_kind == "debrief"
        assert cards[0].citations[0].target.session_date == "2026-12-18"
        assert results and results[0]["citations"][0]["ref"] == 1
        assert len(embeddings.calls) >= 1
    finally:
        await store.close()
        await db.close()


@pytest.mark.asyncio
async def test_rag_graph_respects_private_memory_level_zero():
    db, state, store, embeddings = await _seeded_state(fail_embeddings=False)
    try:
        args = json.dumps({"query": "NVDA breakouts", "source_kinds": None, "symbol": None, "playbook_id": None, "limit": 5})
        events = [
            ev async for ev in stream_rag_search(
                state=state, db=db, raw_args=args, memory_level=0, index=0, provider="openai", key="sk-test",
            )
        ]
        cards = [v.card for k, v in events if k == "chunk" and v.type == "card"]
        assert len(cards) == 1
        assert cards[0].status == "unavailable"
        assert cards[0].citations == []
        assert embeddings.calls == []
    finally:
        await store.close()
        await db.close()


@pytest.mark.asyncio
async def test_rag_graph_falls_back_to_fts_when_embeddings_fail():
    db, state, store, _ = await _seeded_state(fail_embeddings=True)
    try:
        args = json.dumps({"query": "Defensive LPB 20 SMA", "source_kinds": ["playbook"], "symbol": None, "playbook_id": None, "limit": 5})
        events = [
            ev async for ev in stream_rag_search(
                state=state, db=db, raw_args=args, memory_level=1, index=0, provider="openai", key="sk-test",
            )
        ]
        cards = [v.card for k, v in events if k == "chunk" and v.type == "card"]
        assert len(cards) == 1
        assert cards[0].backend == "fts_only"
        assert cards[0].status == "available"
        assert cards[0].citations[0].source_kind == "playbook"
    finally:
        await store.close()
        await db.close()
