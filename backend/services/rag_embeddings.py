"""Fixed-destination provider embeddings client with graceful FTS5-only fallback."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from models.agent_runtime import ProviderId

log = logging.getLogger("parallax.rag.embeddings")

EMBEDDING_DIM = 512
EMBEDDING_ENDPOINTS: dict[ProviderId, str] = {
    "openai": "https://api.openai.com/v1/embeddings",
    "openrouter": "https://openrouter.ai/api/v1/embeddings",
    "vercel": "https://ai-gateway.vercel.sh/v1/embeddings",
}
EMBEDDING_MODELS: dict[ProviderId, str] = {
    "openai": "text-embedding-3-small",
    "openrouter": "openai/text-embedding-3-small",
    "vercel": "openai/text-embedding-3-small",
}
_BATCH_SIZE = 32


class RagEmbeddingClient:
    """Calls fixed-destination embedding endpoints; returns None on any error for FTS5 fallback."""

    def __init__(self, *, transport: Any = None, dim: int = EMBEDDING_DIM) -> None:
        self.transport = transport
        self.dim = dim

    async def embed_texts(
        self,
        texts: list[str],
        *,
        provider: ProviderId,
        key: str | None,
    ) -> list[list[float]] | None:
        """Embed a list of texts in batches, or return None if unavailable."""
        if not texts or not key or provider not in EMBEDDING_ENDPOINTS:
            return None
        vectors: list[list[float]] = []
        for offset in range(0, len(texts), _BATCH_SIZE):
            batch = texts[offset : offset + _BATCH_SIZE]
            result = await self._embed_batch(batch, provider=provider, key=key)
            if result is None:
                return None
            vectors.extend(result)
        return vectors

    async def _embed_batch(
        self,
        batch: list[str],
        *,
        provider: ProviderId,
        key: str,
    ) -> list[list[float]] | None:
        body: dict[str, Any] = {
            "model": EMBEDDING_MODELS[provider],
            "input": batch,
            "dimensions": self.dim,
        }
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        try:
            async with asyncio.timeout(15):
                async with httpx.AsyncClient(
                    transport=self.transport,
                    timeout=12,
                    trust_env=False,
                    follow_redirects=False,
                ) as client:
                    resp = await client.post(EMBEDDING_ENDPOINTS[provider], json=body, headers=headers)
                    resp.raise_for_status()
                    return _parse_embeddings_response(resp.json(), expected=len(batch), dim=self.dim)
        except (TimeoutError, httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            log.debug("Embeddings unavailable for %s (%s); falling back to FTS5.", provider, type(exc).__name__)
            return None


def _parse_embeddings_response(
    payload: Any,
    *,
    expected: int,
    dim: int,
) -> list[list[float]] | None:
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != expected:
        return None
    ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
    vectors: list[list[float]] = []
    for item in ordered:
        raw = item.get("embedding")
        if not isinstance(raw, list) or len(raw) != dim:
            return None
        vectors.append([float(v) for v in raw])
    return vectors
