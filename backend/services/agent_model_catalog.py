import asyncio
import json

import httpx
from pydantic import ValidationError

from models.agent_runtime import AgentModelCatalog, CatalogModel, ProviderId, ProviderSelection


class CatalogUnavailable(RuntimeError):
    pass


MODEL_ENDPOINTS = {
    "openai": "https://api.openai.com/v1/models",
    "openrouter": "https://openrouter.ai/api/v1/models",
    "vercel": "https://ai-gateway.vercel.sh/v1/models",
}
MAX_CATALOG_BYTES = 8 * 1024 * 1024
NON_CHAT_TYPES = {"embedding", "image", "video", "moderation", "realtime", "speech", "transcription", "rerank", "decisions"}
OPENAI_NON_CHAT_PREFIXES = (
    "text-embedding-", "dall-e-", "gpt-image-", "whisper-", "tts-", "omni-moderation-",
    "text-moderation-", "gpt-realtime", "sora-",
)


async def _read_model_catalog(client: httpx.AsyncClient, provider: ProviderId, key: str):
    params = {"output_modalities": "all"} if provider == "openrouter" else None
    async with client.stream("GET", MODEL_ENDPOINTS[provider], params=params,
                             headers={"Authorization": f"Bearer {key}"}) as response:
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes():
            if len(body) + len(chunk) > MAX_CATALOG_BYTES:
                raise CatalogUnavailable
            body.extend(chunk)
    return json.loads(body)


async def list_provider_models(provider: ProviderId, key: str, *, transport=None) -> AgentModelCatalog:
    try:
        async with asyncio.timeout(12), httpx.AsyncClient(
            transport=transport, timeout=8, trust_env=False, follow_redirects=False,
        ) as client:
            payload = await _read_model_catalog(client, provider, key)
        return AgentModelCatalog(provider=provider, items=_catalog_models(provider, key, payload))
    except (TimeoutError, httpx.HTTPError, ValueError, TypeError):
        raise CatalogUnavailable from None


def _catalog_models(provider: ProviderId, key: str, payload) -> list[CatalogModel]:
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise CatalogUnavailable
    models = {}
    for item in payload["data"]:
        if not isinstance(item, dict):
            continue
        model_id = item.get("id")
        if not isinstance(model_id, str) or not model_id or len(model_id) > 240 or not model_id.isprintable() or key in model_id:
            continue
        label = item.get("name")
        label = " ".join(label.split())[:120] if isinstance(label, str) and key not in label else ""
        compatibility, reason = _compatibility(provider, model_id, item)
        models.setdefault(model_id, CatalogModel(id=model_id, label=label or model_id, compatibility=compatibility, reason=reason))
    return sorted(models.values(), key=lambda model: (model.label.casefold(), model.id))


def _explicitly_excludes_text(modalities) -> bool:
    return isinstance(modalities, list) and bool(modalities) and all(isinstance(value, str) for value in modalities) and "text" not in modalities


def _compatibility(provider: ProviderId, model_id: str, item: dict):
    try:
        ProviderSelection(provider=provider, model=model_id)
    except ValidationError:
        return "incompatible", "Orbit requires a specific model ID for this provider."
    family = model_id if provider == "openai" else model_id.removeprefix("openai/") if model_id.startswith("openai/") else None
    model_type = item.get("type")
    if (isinstance(model_type, str) and model_type in NON_CHAT_TYPES) or (family and family.startswith(OPENAI_NON_CHAT_PREFIXES)):
        return "incompatible", "This model does not support Orbit's text conversations."
    architecture = item.get("architecture")
    if isinstance(architecture, dict) and any(_explicitly_excludes_text(architecture.get(name))
                                                for name in ("input_modalities", "output_modalities")):
        return "incompatible", "This model does not support text input and output."
    endpoints = item.get("endpoints")
    if provider == "openrouter" and isinstance(endpoints, list) and endpoints and all(isinstance(endpoint, str) for endpoint in endpoints):
        if "/api/v1/chat/completions" not in endpoints:
            return "incompatible", "The provider does not list Chat Completions for this model."
        return "compatible", None
    return "unknown", None
