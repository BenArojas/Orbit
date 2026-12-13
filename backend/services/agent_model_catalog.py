import asyncio
from datetime import date, datetime, timezone
import json
from time import monotonic
import re

import httpx
from pydantic import ValidationError

from models.agent_runtime import (
    AgentModelCatalog, CapabilityProfile, CapabilityTask, CatalogModel,
    ModelPolicy, ModelReadiness, ProviderEndpoint, ProviderId, ProviderSelection,
)


class CatalogUnavailable(RuntimeError):
    pass


MODEL_ENDPOINTS = {
    "openai": "https://api.openai.com/v1/models",
    "openrouter": "https://openrouter.ai/api/v1/models",
    "vercel": "https://ai-gateway.vercel.sh/v1/models",
}
PROVIDER_ENDPOINTS: dict[ProviderId, ProviderEndpoint] = {
    "openai": "responses",
    "openrouter": "chat_completions",
    "vercel": "chat_completions",
}
MAX_CATALOG_BYTES = 8 * 1024 * 1024
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$")
NON_CHAT_TYPES = {
    "embedding", "image", "video", "moderation", "realtime",
    "speech", "transcription", "rerank", "reranking", "decisions",
}
OPENAI_NON_CHAT_PREFIXES = (
    "text-embedding-", "dall-e-", "gpt-image-", "whisper-", "tts-", "omni-moderation-",
    "text-moderation-", "gpt-realtime", "sora-",
)
# Scoped strictly to direct OpenAI API shutdowns; gateway availability is evaluated independently.
_OPENAI_DIRECT_RETIREMENTS: dict[str, tuple[str, str]] = {
    "gpt-4.1-mini": ("2027-01-14", "gpt-6-luna"),
    "gpt-4.1-mini-2025-04-14": ("2027-01-14", "gpt-6-luna"),
    "gpt-4.1": ("2027-01-14", "gpt-6-luna"),
    "gpt-4.1-2025-04-14": ("2027-01-14", "gpt-6-luna"),
    "gpt-4.1-nano": ("2026-10-23", "gpt-6-luna"),
    "gpt-4.1-nano-2025-04-14": ("2026-10-23", "gpt-6-luna"),
    "gpt-4o": ("2027-01-14", "gpt-6-luna"),
    "gpt-4o-2024-08-06": ("2027-01-14", "gpt-6-luna"),
    "gpt-4o-2024-11-20": ("2027-01-14", "gpt-6-luna"),
    "gpt-4o-mini": ("2027-01-14", "gpt-6-luna"),
    "gpt-4o-mini-2024-07-18": ("2027-01-14", "gpt-6-luna"),
    "gpt-5": ("2026-12-11", "gpt-6.2-sol"),
    "gpt-5-2025-08-07": ("2026-12-11", "gpt-6.2-sol"),
    "gpt-5-mini": ("2026-12-11", "gpt-6.1-terra"),
    "gpt-5-mini-2025-08-07": ("2026-12-11", "gpt-6.1-terra"),
    "gpt-5-nano": ("2026-12-11", "gpt-6-luna"),
    "gpt-5-nano-2025-08-07": ("2026-12-11", "gpt-6-luna"),
    "o3": ("2026-12-11", "gpt-6.2-sol"),
    "o3-2025-04-16": ("2026-12-11", "gpt-6.2-sol"),
    "gpt-5.1": ("2027-04-01", "gpt-6.2-sol"),
    "gpt-5.1-2025-11-13": ("2027-04-01", "gpt-6.2-sol"),
    "gpt-5.4-nano": ("2027-04-01", "gpt-6-luna"),
    "gpt-5.4-nano-2026-03-17": ("2027-04-01", "gpt-6-luna"),
}


MODEL_POLICY = ModelPolicy(
    openai_retirements={model: retirement for model, (retirement, _) in _OPENAI_DIRECT_RETIREMENTS.items()},
    non_chat_prefixes=OPENAI_NON_CHAT_PREFIXES,
)


class CatalogChecks:
    def __init__(self):
        self._entries: dict[ProviderId, tuple[float, dict[str, CatalogModel]]] = {}
        self._generation: dict[ProviderId, int] = {}

    def invalidate(self, provider: ProviderId) -> None:
        self._entries.pop(provider, None)
        self._generation[provider] = self.generation(provider) + 1

    def generation(self, provider: ProviderId) -> int:
        return self._generation.get(provider, 0)

    def remember(self, catalog: AgentModelCatalog) -> None:
        restrictions = {item.id: item for item in catalog.items
                        if item.retirement_date or item.compatibility == "incompatible"}
        self._entries[catalog.provider] = (monotonic() + 300, restrictions)

    def for_selection(self, selection: ProviderSelection) -> AgentModelCatalog | None:
        entry = self._entries.get(selection.provider)
        if entry is None or monotonic() >= entry[0]:
            return None
        item = entry[1].get(selection.model_id)
        return AgentModelCatalog(provider=selection.provider, items=[item]) if item else None


def _standard_task_profiles(
    provider: ProviderId, model: str, *, verified: bool, tools_require_reasoning_none: bool = False,
) -> list[CapabilityProfile]:
    endpoint = PROVIDER_ENDPOINTS[provider]
    prefix = f"{provider}.{endpoint}.{model}"
    return [
        CapabilityProfile(
            name=f"{prefix}.chat", provider=provider, endpoint=endpoint, model=model, task="chat",
            supports_text=True, supports_images=True, supports_tools=True, verified=verified,
            chat_completions_tools_require_reasoning_none=tools_require_reasoning_none,
        ),
        CapabilityProfile(
            name=f"{prefix}.inspect.v1", provider=provider, endpoint=endpoint, model=model,
            task="inspect", schema_version="inspect.v1", supports_text=True, supports_images=True, verified=verified,
        ),
        CapabilityProfile(
            name=f"{prefix}.critique", provider=provider, endpoint=endpoint, model=model,
            task="critique", supports_text=True, verified=verified,
        ),
        CapabilityProfile(
            name=f"{prefix}.debrief", provider=provider, endpoint=endpoint, model=model,
            task="debrief", supports_text=True, verified=verified,
        ),
    ]


def _build_capability_profiles() -> dict[tuple[ProviderId, ProviderEndpoint, str, CapabilityTask, str | None], CapabilityProfile]:
    profiles: list[CapabilityProfile] = [
        *_standard_task_profiles("openai", "gpt-4.1-mini", verified=True),
        *_standard_task_profiles("openai", "gpt-6-luna", verified=False),
        CapabilityProfile(
            name="openai.responses.gpt-6-luna.structured_review.v1", provider="openai", endpoint="responses",
            model="gpt-6-luna", task="structured_review", schema_version="comparison.v1",
            supports_text=True, supports_strict_json=True, verified=False,
        ),
    ]
    for gateway in ("openrouter", "vercel"):
        profiles.extend(_standard_task_profiles(gateway, "openai/gpt-4.1-mini", verified=True))
        profiles.extend(_standard_task_profiles(
            gateway, "openai/gpt-6-luna", verified=False, tools_require_reasoning_none=True,
        ))
        profiles.append(CapabilityProfile(
            name=f"{gateway}.chat_completions.openai/gpt-6-luna.structured_review.v1",
            provider=gateway, endpoint="chat_completions", model="openai/gpt-6-luna",
            task="structured_review", schema_version="comparison.v1",
            supports_text=True, supports_strict_json=False, verified=False,
        ))
    return {(p.provider, p.endpoint, p.model, p.task, p.schema_version): p for p in profiles}


CAPABILITY_PROFILES = _build_capability_profiles()


def capability_profile(
    selection: ProviderSelection,
    task: CapabilityTask,
    *,
    schema_version: str | None = None,
    catalog: AgentModelCatalog | None = None,
) -> CapabilityProfile:
    endpoint = PROVIDER_ENDPOINTS[selection.provider]
    scoped_catalog = catalog if catalog is not None and catalog.provider == selection.provider else None
    item = next((entry for entry in scoped_catalog.items if entry.id == selection.model_id), None) if scoped_catalog else None
    if model_readiness(selection, scoped_catalog if item else None).state == "unavailable":
        return CapabilityProfile(
            name="unsupported", provider=selection.provider, endpoint=endpoint, model=selection.model_id,
            task=task, schema_version=schema_version,
            supports_text=False, supports_images=False, supports_tools=False,
            supports_strict_json=False, verified=False,
        )
    key = (selection.provider, endpoint, selection.model_id, task, schema_version)
    if key in CAPABILITY_PROFILES:
        return CAPABILITY_PROFILES[key]
    return CapabilityProfile(
        name="unprofiled", provider=selection.provider, endpoint=endpoint, model=selection.model_id,
        task=task, schema_version=schema_version,
        supports_text=bool(item is not None and item.compatibility == "compatible"),
        supports_images=selection.supports_images, supports_tools=selection.supports_tools,
        supports_strict_json=False, verified=False,
    )


def supports_strict_json(
    selection: ProviderSelection,
    task: CapabilityTask,
    *,
    schema_version: str,
    catalog: AgentModelCatalog | None = None,
) -> bool:
    # Catalog presence and custom_tools never establish strict JSON schema adherence.
    profile = capability_profile(selection, task, schema_version=schema_version, catalog=catalog)
    return bool(profile.supports_strict_json and profile.verified)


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


async def list_provider_models(
    provider: ProviderId, key: str, *, transport=None, as_of: date | None = None,
) -> AgentModelCatalog:
    try:
        async with asyncio.timeout(12), httpx.AsyncClient(
            transport=transport, timeout=8, trust_env=False, follow_redirects=False,
        ) as client:
            payload = await _read_model_catalog(client, provider, key)
        return AgentModelCatalog(provider=provider, items=_catalog_models(provider, key, payload, as_of=as_of))
    except (TimeoutError, httpx.HTTPError, ValueError, TypeError):
        raise CatalogUnavailable from None


def _parse_iso_date(value) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        if _ISO_DATE_RE.fullmatch(value):
            return date.fromisoformat(value)
        if _ISO_DATETIME_RE.fullmatch(value):
            return datetime.fromisoformat(value).astimezone(timezone.utc).date()
    except (ValueError, OverflowError):
        return None
    return None


def _catalog_retirement_date(provider: ProviderId, item: dict) -> str | None:
    raw = item.get("shutdown_date") if provider == "openai" else item.get("expiration_date") if provider == "openrouter" else None
    parsed = _parse_iso_date(raw)
    return parsed.isoformat() if parsed else None


def _catalog_models(provider: ProviderId, key: str, payload, *, as_of: date | None = None) -> list[CatalogModel]:
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise CatalogUnavailable
    today = as_of or datetime.now(timezone.utc).date()
    models = {}
    for item in payload["data"]:
        if not isinstance(item, dict):
            continue
        model_id = item.get("id")
        if not isinstance(model_id, str) or not model_id or len(model_id) > 240 or not model_id.isprintable() or key in model_id:
            continue
        label = item.get("name")
        label = " ".join(label.split())[:120] if isinstance(label, str) and key not in label else ""
        retirement_date = _catalog_retirement_date(provider, item)
        effective_retirement, _ = _resolve_retirement_dates(provider, model_id, retirement_date)
        compatibility, reason = _compatibility(provider, model_id, item, retirement_date=effective_retirement, today=today)
        models.setdefault(model_id, CatalogModel(
            id=model_id, label=label or model_id, compatibility=compatibility,
            reason=reason, retirement_date=effective_retirement,
        ))
    return sorted(models.values(), key=lambda model: (model.label.casefold(), model.id))


def _explicitly_excludes_text(modalities) -> bool:
    return isinstance(modalities, list) and bool(modalities) and all(isinstance(value, str) for value in modalities) and "text" not in modalities


def _is_non_chat_model_id(provider: ProviderId, model_id: str) -> bool:
    family = model_id if provider == "openai" else model_id.removeprefix("openai/") if model_id.startswith("openai/") else None
    return bool(family and family.startswith(OPENAI_NON_CHAT_PREFIXES))


def _compatibility(
    provider: ProviderId, model_id: str, item: dict, *, retirement_date: str | None = None, today: date | None = None,
):
    try:
        ProviderSelection(provider=provider, model=model_id)
    except ValidationError:
        return "incompatible", "Orbit requires a specific model ID for this provider."
    model_type = item.get("type")
    if (isinstance(model_type, str) and model_type in NON_CHAT_TYPES) or _is_non_chat_model_id(provider, model_id):
        return "incompatible", "This model does not support Orbit's text conversations."
    architecture = item.get("architecture")
    modalities = item.get("modalities")
    if (isinstance(architecture, dict) and any(_explicitly_excludes_text(architecture.get(name))
                                               for name in ("input_modalities", "output_modalities"))) or (
        isinstance(modalities, dict) and any(_explicitly_excludes_text(modalities.get(name))
                                             for name in ("input", "output"))
    ):
        return "incompatible", "This model does not support text input and output."
    parsed_retirement = _parse_iso_date(retirement_date)
    if parsed_retirement is not None and (today or datetime.now(timezone.utc).date()) >= parsed_retirement:
        return "incompatible", f"This model retired on {parsed_retirement.isoformat()} and is no longer available."
    endpoints = item.get("endpoints")
    if provider == "openrouter" and isinstance(endpoints, list) and endpoints and all(isinstance(endpoint, str) for endpoint in endpoints):
        if "/api/v1/chat/completions" not in endpoints:
            return "incompatible", "The provider does not list Chat Completions for this model."
        return "compatible", None
    return "unknown", None


def _resolve_retirement_dates(provider: ProviderId, effective_model: str, catalog_date: str | None) -> tuple[str | None, str | None]:
    published_date, replacement = _OPENAI_DIRECT_RETIREMENTS.get(effective_model, (None, None)) if provider == "openai" else (None, None)
    dates = [parsed for raw in (published_date, catalog_date) if (parsed := _parse_iso_date(raw))]
    return (min(dates).isoformat() if dates else None), replacement


def model_readiness(
    selection: ProviderSelection,
    catalog: AgentModelCatalog | None = None,
    as_of: date | datetime | None = None,
) -> ModelReadiness:
    effective = selection.model_id
    if isinstance(as_of, datetime):
        as_of = as_of.astimezone(timezone.utc).date() if as_of.tzinfo else as_of.date()
    today = as_of or datetime.now(timezone.utc).date()
    scoped_catalog = catalog if catalog is not None and catalog.provider == selection.provider else None
    item = next((entry for entry in scoped_catalog.items if entry.id == effective), None) if scoped_catalog else None
    retirement_date, replacement = _resolve_retirement_dates(selection.provider, effective, item.retirement_date if item else None)
    retired = (parsed := _parse_iso_date(retirement_date)) is not None and today >= parsed
    if _is_non_chat_model_id(selection.provider, effective) or retired:
        return ModelReadiness(
            effective_model=effective, state="unavailable",
            retirement_date=retirement_date, replacement_candidate=replacement,
        )
    if scoped_catalog is not None:
        if item is None or item.compatibility == "incompatible":
            return ModelReadiness(
                effective_model=effective, state="unavailable",
                retirement_date=retirement_date, replacement_candidate=replacement,
            )
        state = "retiring" if retirement_date else "available"
    else:
        state = "retiring" if retirement_date else "unknown"
    return ModelReadiness(
        effective_model=effective, state=state,
        retirement_date=retirement_date, replacement_candidate=replacement,
    )
