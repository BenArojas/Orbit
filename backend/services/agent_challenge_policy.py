"""Route authorization policy for Phase 2B setup-comparison challenges. Production starts closed."""
from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import BaseModel, ConfigDict

from models.agent_challenge import (
    CHALLENGE_SCHEMA_VERSION,
    CHALLENGE_TASK,
    ChallengeUnavailableCode,
    ExpectedRoute,
)
from models.agent_runtime import (
    AgentSettings,
    CapabilityProfile,
    CapabilityTask,
    ProviderEndpoint,
    ProviderId,
)
from services.agent_model_catalog import (
    CAPABILITY_PROFILES,
    PROVIDER_ENDPOINTS,
    CatalogChecks,
    model_readiness,
)
from services.agent_provider import Provider


class RouteRule(BaseModel):
    """Explicitly permitted comparison-review route rule."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: ProviderId
    endpoint: ProviderEndpoint
    model: str
    upstream: str
    task: Literal["structured_review"] = CHALLENGE_TASK
    schema_version: Literal["comparison.v1"] = CHALLENGE_SCHEMA_VERSION
    allow_categorical_facts: bool = False
    include_playbook: bool = False
    include_posture: bool = False
    require_zero_data_retention: bool = True


class ChallengePolicy(BaseModel):
    """Server-side policy controlling comparison challenges; production has zero approved routes."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: bool = False
    policy_version: str = "prod.closed.v1"
    approved_routes: tuple[RouteRule, ...] = ()
    verified_profiles: dict[
        tuple[ProviderId, ProviderEndpoint, str, CapabilityTask, str | None],
        CapabilityProfile,
    ] | None = None


PRODUCTION_POLICY = ChallengePolicy(
    enabled=False,
    policy_version="prod.closed.v1",
    approved_routes=(),
)


class ApprovedRoute(BaseModel):
    """Bound route authorization carrying exact destination, upstream, and versions."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: ProviderId
    endpoint: ProviderEndpoint
    url: str
    model: str
    upstream: str
    task: Literal["structured_review"] = CHALLENGE_TASK
    schema_version: Literal["comparison.v1"] = CHALLENGE_SCHEMA_VERSION
    include_playbook: bool = False
    include_posture: bool = False
    zero_data_retention: bool = False
    credential_generation: int
    settings_version: str
    policy_version: str


class PolicyDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    approved: bool
    route: ApprovedRoute | None = None
    denial_code: ChallengeUnavailableCode | Literal["changed"] | None = None


def _deny(code: ChallengeUnavailableCode | Literal["changed"]) -> PolicyDecision:
    return PolicyDecision(approved=False, denial_code=code)


def _lookup_profile(
    policy: ChallengePolicy,
    provider: ProviderId,
    endpoint: ProviderEndpoint,
    model_id: str,
) -> CapabilityProfile | None:
    profiles = policy.verified_profiles if policy.verified_profiles is not None else CAPABILITY_PROFILES
    return profiles.get((provider, endpoint, model_id, CHALLENGE_TASK, CHALLENGE_SCHEMA_VERSION))


def _match_route_rule(
    policy: ChallengePolicy,
    provider: ProviderId,
    endpoint: ProviderEndpoint,
    model_id: str,
) -> RouteRule | None:
    for rule in policy.approved_routes:
        if (
            rule.provider == provider
            and rule.endpoint == endpoint
            and rule.model == model_id
            and rule.task == CHALLENGE_TASK
            and rule.schema_version == CHALLENGE_SCHEMA_VERSION
        ):
            return rule
    return None


def _validate_rule_and_profile(
    conn, endpoint: ProviderEndpoint, policy: ChallengePolicy,
) -> tuple[RouteRule | None, str | None]:
    profile = _lookup_profile(policy, conn.provider, endpoint, conn.model_id)
    if not profile or not profile.verified or not profile.supports_strict_json or not profile.supports_text:
        return None, None
    if (profile.provider, profile.endpoint, profile.model, profile.task, profile.schema_version) != (
        conn.provider, endpoint, conn.model_id, CHALLENGE_TASK, CHALLENGE_SCHEMA_VERSION,
    ):
        return None, None
    rule = _match_route_rule(policy, conn.provider, endpoint, conn.model_id)
    if rule is None or not rule.allow_categorical_facts or not rule.upstream.strip():
        return None, None
    if conn.provider == "openai" and rule.upstream != "openai":
        return None, None
    if conn.provider != "openai" and not rule.require_zero_data_retention:
        return None, None
    url = Provider.endpoints.get(conn.provider)
    if not url or not url.startswith("https://"):
        return None, None
    return rule, url


def authorize(
    settings: AgentSettings | None,
    expected: ExpectedRoute,
    checks: CatalogChecks,
    policy: ChallengePolicy,
) -> PolicyDecision:
    """Authorize one comparison challenge route against saved settings, readiness, profile, and policy."""
    if not policy.enabled or not policy.approved_routes:
        return _deny("disabled")
    if settings is None:
        return _deny("unsupported_route")
    conn = settings.connection
    if conn.provider != expected.provider or conn.model_id != expected.model:
        return _deny("changed")
    if model_readiness(conn, checks.for_selection(conn)).state == "unavailable":
        return _deny("unsupported_route")
    endpoint = PROVIDER_ENDPOINTS[conn.provider]
    rule, url = _validate_rule_and_profile(conn, endpoint, policy)
    if rule is None or url is None:
        return _deny("unsupported_route")
    settings_ver = hashlib.sha256(settings.model_dump_json().encode("utf-8")).hexdigest()[:16]
    return PolicyDecision(
        approved=True,
        route=ApprovedRoute(
            provider=conn.provider, endpoint=endpoint, url=url, model=conn.model_id,
            upstream=rule.upstream.strip(), include_playbook=rule.include_playbook,
            include_posture=rule.include_posture, zero_data_retention=rule.require_zero_data_retention,
            credential_generation=checks.generation(conn.provider),
            settings_version=settings_ver, policy_version=policy.policy_version,
        ),
    )
