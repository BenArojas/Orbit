"""Single-flight, deadline-bounded Phase 2B comparison challenge coordinator."""
from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import httpx
from pydantic import ValidationError

from domain.agent_challenge import (
    ChoiceChangedError,
    InvalidChoiceError,
    PacketBuildContext,
    build_options,
    build_packet,
    validate_choice,
)
from models.agent_challenge import (
    ChallengeAbstainedReply,
    ChallengeChangedReply,
    ChallengeReply,
    ChallengeRequest,
    ChallengeReviewedReply,
    ChallengeUnavailableCode,
    ChallengeUnavailableReply,
    ExpectedRoute,
)
from models.agent_comparison import ComparisonReadyResult
from models.agent_runtime import AgentSettings, StoredAgentSettings
from services.agent_challenge_policy import (
    PRODUCTION_POLICY,
    ApprovedRoute,
    ChallengePolicy,
    authorize,
)
from services.agent_comparison import resolve_comparison, revalidate
from services.agent_keychain import KeychainUnavailable
from services.agent_model_catalog import CatalogChecks
from services.agent_privacy import SETTING_KEY
from services.agent_provider import (
    Provider,
    StructuredReviewInvalidResponse,
    StructuredReviewProviderError,
    StructuredReviewTimeout,
)


@dataclass
class _JobOutcome:
    status: str
    finding: Any = None
    valid_until: str | None = None
    reason: str | None = None
    limitations: tuple = ()
    code: ChallengeUnavailableCode | None = None


@dataclass
class _ChallengeJob:
    coalesce_key: tuple[Any, ...]
    runner: Callable[[], Any]
    future: asyncio.Future[_JobOutcome]
    waiters: int = 0
    task: asyncio.Task[None] | None = None


def _reply_from_outcome(request_id: str, outcome: _JobOutcome) -> ChallengeReply:
    if outcome.status == "reviewed":
        return ChallengeReviewedReply(
            request_id=request_id,
            finding=outcome.finding,
            valid_until=outcome.valid_until or "",
        )
    if outcome.status == "abstained":
        return ChallengeAbstainedReply(
            request_id=request_id,
            reason=outcome.reason or "model_abstained",  # type: ignore[arg-type]
            limitations=outcome.limitations,
        )
    if outcome.status == "changed":
        return ChallengeChangedReply(request_id=request_id)
    return ChallengeUnavailableReply(
        request_id=request_id,
        code=outcome.code or "provider_error",
    )


async def _load_settings_strict(db: Any) -> AgentSettings | None:
    if db is None:
        return None
    raw = await db.get_setting(SETTING_KEY)
    if raw is None:
        return AgentSettings()
    try:
        return StoredAgentSettings.load(raw)
    except (ValidationError, ValueError, TypeError):
        return None


def _parse_utc(raw: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except ValueError:
        return None


class ComparisonChallengeService:
    """Owns one foreground comparison challenge, duplicate joining, latest replacement, and cleanup."""

    def __init__(
        self,
        *,
        provider: Provider | None = None,
        policy: ChallengePolicy = PRODUCTION_POLICY,
        transport: Any = None,
        mono: Callable[[], float] = time.monotonic,
        now_utc: Callable[[], datetime] | None = None,
        total_timeout_sec: float = 6.0,
    ) -> None:
        self._provider = provider or Provider(transport=transport)
        self._policy = policy
        self._transport = transport if transport is not None else self._provider.transport
        self._mono = mono
        self._now_utc = now_utc or (lambda: datetime.now(timezone.utc))
        self._total_timeout_sec = total_timeout_sec
        self._client: httpx.AsyncClient | None = None
        self._active: _ChallengeJob | None = None
        self._pending: _ChallengeJob | None = None
        self._epoch = 0
        self._closed = False
        self._mutations = 0
        self._sequence = 0
        self._latest = 0

    @contextlib.contextmanager
    def route_change(self):
        self._mutations += 1
        self.invalidate()
        try:
            yield
        finally:
            self._mutations -= 1
            self.invalidate()


    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                transport=self._transport,
                trust_env=False,
                follow_redirects=False,
            )
        return self._client

    def invalidate(self) -> None:
        """Invalidate in-flight and pending work after settings or key mutations."""
        self._epoch += 1
        if self._pending is not None:
            self._finish_job(self._pending, _JobOutcome(status="changed"))
            self._pending = None
        if self._active is not None:
            if not self._active.future.done():
                self._active.future.set_result(_JobOutcome(status="changed"))
            if self._active.task is not None and not self._active.task.done():
                self._active.task.cancel()

    async def aclose(self) -> None:
        """Cancel and drain active tasks and close the dedicated HTTP client."""
        self._closed = True
        self.invalidate()
        active_task = self._active.task if self._active is not None else None
        if active_task is not None and not active_task.done():
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await active_task
        self._active = None
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _finish_job(self, job: _ChallengeJob, outcome: _JobOutcome) -> None:
        if not job.future.done():
            job.future.set_result(outcome)

    def _start_job(self, job: _ChallengeJob) -> None:
        self._active = job

        async def _drive() -> None:
            try:
                outcome = await job.runner()
            except asyncio.CancelledError:
                outcome = _JobOutcome(status="changed")
            except Exception:
                outcome = _JobOutcome(status="unavailable", code="provider_error")
            self._finish_job(job, outcome)
        job.task = asyncio.create_task(_drive())
        job.task.add_done_callback(lambda _: self._advance(job))

    def _advance(self, job: _ChallengeJob) -> None:
        if self._active is not job:
            return
        self._finish_job(job, _JobOutcome(status="changed"))
        self._active = None
        nxt, self._pending = self._pending, None
        if nxt is not None and nxt.waiters and not nxt.future.done() and not self._closed:
            self._start_job(nxt)

    def _enqueue_or_join(self, coalesce_key: tuple[Any, ...], runner: Callable[[], Any]) -> _ChallengeJob:
        if self._active is not None and self._active.coalesce_key == coalesce_key and not self._active.future.done():
            return self._active
        if self._pending is not None and self._pending.coalesce_key == coalesce_key and not self._pending.future.done():
            return self._pending
        loop = asyncio.get_running_loop()
        job = _ChallengeJob(coalesce_key=coalesce_key, runner=runner, future=loop.create_future())
        if self._active is None:
            self._start_job(job)
        else:
            if self._pending is not None:
                self._finish_job(self._pending, _JobOutcome(status="changed"))
            self._pending = job
            self._finish_job(self._active, _JobOutcome(status="changed"))
            if self._active.task and not self._active.task.done():
                self._active.task.cancel()
        return job

    def _release_waiter(self, job: _ChallengeJob) -> None:
        job.waiters = max(0, job.waiters - 1)
        if job.waiters > 0:
            return
        if self._pending is job:
            self._pending = None
            self._finish_job(job, _JobOutcome(status="changed"))
        elif self._active is job and job.task is not None and not job.task.done():
            self._finish_job(job, _JobOutcome(status="changed"))
            job.task.cancel()

    async def _await_job(self, request_id: str, job: _ChallengeJob, deadline: float) -> ChallengeReply:
        job.waiters += 1
        try:
            remaining = deadline - self._mono()
            if remaining <= 0:
                return ChallengeUnavailableReply(request_id=request_id, code="timeout")
            outcome = await asyncio.wait_for(asyncio.shield(job.future), timeout=remaining)
            return _reply_from_outcome(request_id, outcome)
        except TimeoutError:
            return ChallengeUnavailableReply(request_id=request_id, code="timeout")
        finally:
            self._release_waiter(job)

    async def challenge(
        self, request: ChallengeRequest, *, adapter: Any, db: Any, rs: Any,
        assessment: Any, checks: CatalogChecks, keys: dict[str, Any],
    ) -> ChallengeReply:
        """Execute or coalesce one bounded, verified setup-comparison challenge."""
        if self._closed or not self._policy.enabled or not self._policy.approved_routes:
            return ChallengeUnavailableReply(request_id=request.request_id, code="disabled")
        if not isinstance(self._transport, httpx.MockTransport) or self._policy.verified_profiles is None:
            return ChallengeUnavailableReply(request_id=request.request_id, code="disabled")
        if self._mutations:
            return ChallengeChangedReply(request_id=request.request_id)
        self._sequence += 1
        try:
            async with asyncio.timeout(self._total_timeout_sec):
                return await self._prepare(
                    request, self._sequence, adapter=adapter, db=db, rs=rs, assessment=assessment, checks=checks, keys=keys,
                )
        except TimeoutError:
            return ChallengeUnavailableReply(request_id=request.request_id, code="timeout")
        except Exception:
            return ChallengeUnavailableReply(request_id=request.request_id, code="evidence_unavailable")

    async def _prepare(
        self, request: ChallengeRequest, sequence: int, *, adapter: Any, db: Any, rs: Any,
        assessment: Any, checks: CatalogChecks, keys: dict[str, Any],
    ) -> ChallengeReply:
        deadline, start_epoch = self._mono() + self._total_timeout_sec, self._epoch
        expected = ExpectedRoute(provider=request.expected_provider, model=request.expected_model)
        decision = authorize(await _load_settings_strict(db), expected, checks, self._policy)
        if not decision.approved or decision.route is None:
            if decision.denial_code == "changed":
                return ChallengeChangedReply(request_id=request.request_id)
            return ChallengeUnavailableReply(request_id=request.request_id, code=decision.denial_code or "unsupported_route")
        resolved = await resolve_comparison(request.selection, adapter=adapter, db=db, rs=rs, assessment=assessment)
        if self._epoch != start_epoch or self._closed or self._mutations:
            return ChallengeChangedReply(request_id=request.request_id)
        if self._mono() >= deadline:
            return ChallengeUnavailableReply(request_id=request.request_id, code="timeout")
        if resolved.status != "ready":
            return ChallengeUnavailableReply(request_id=request.request_id, code="evidence_unavailable")
        options = build_options(resolved)
        if not options:
            return ChallengeAbstainedReply(request_id=request.request_id, reason="no_supported_objection",
                                          limitations=resolved.limitations)
        route = decision.route
        ckey = (
            resolved.snapshot.scope.generation, request.selection.model_dump_json(),
            resolved.comparison_key, route.provider, route.model, route.upstream,
            route.credential_generation, route.schema_version, route.policy_version, route.settings_version, start_epoch,
        )
        if sequence < self._latest and not any(
            j and j.coalesce_key == ckey and not j.future.done() for j in (self._active, self._pending)
        ):
            return ChallengeChangedReply(request_id=request.request_id)
        self._latest = max(self._latest, sequence)
        job = self._enqueue_or_join(ckey, lambda: self._execute_locked(
            request=request, expected=expected, initial_route=route, initial_ready=resolved,
            options=options, start_epoch=start_epoch, deadline=deadline, adapter=adapter,
            db=db, rs=rs, assessment=assessment, checks=checks, keys=keys,
        ))
        return await self._await_job(request.request_id, job, deadline)

    async def _recheck_state(
        self,
        request: ChallengeRequest,
        expected: ExpectedRoute,
        initial_route: ApprovedRoute,
        expected_key: str,
        start_epoch: int,
        deadline: float,
        *,
        adapter: Any,
        db: Any,
        rs: Any,
        assessment: Any,
        checks: CatalogChecks,
    ) -> tuple[ComparisonReadyResult | None, _JobOutcome | None]:
        if self._mono() >= deadline:
            return None, _JobOutcome(status="unavailable", code="timeout")
        if self._closed or self._epoch != start_epoch:
            return None, _JobOutcome(status="changed")
        settings = await _load_settings_strict(db)
        decision = authorize(settings, expected, checks, self._policy)
        if not decision.approved or decision.route != initial_route:
            code = decision.denial_code
            if decision.approved or code == "changed":
                return None, _JobOutcome(status="changed")
            return None, _JobOutcome(status="unavailable", code=code or "unsupported_route")
        reval = await revalidate(request.selection, expected_key, adapter=adapter, db=db, rs=rs, assessment=assessment)
        if self._mono() >= deadline:
            return None, _JobOutcome(status="unavailable", code="timeout")
        if (self._epoch != start_epoch or self._closed or self._mutations
                or authorize(settings, expected, checks, self._policy).route != initial_route):
            return None, _JobOutcome(status="changed")
        if reval.status != "ready":
            return None, _JobOutcome(status="changed")
        exp = _parse_utc(reval.valid_until)
        if exp is None or exp <= self._now_utc():
            return None, _JobOutcome(status="unavailable", code="evidence_unavailable")
        return reval, None

    async def _load_key(self, keys: dict[str, Any], provider: str) -> str | None:
        try:
            store = keys.get(provider)
            key = await store.load() if store is not None else None
        except KeychainUnavailable:
            return None
        return key if isinstance(key, str) and key.strip() else None

    async def _dispatch_and_validate(
        self, options: tuple, ready_send: ComparisonReadyResult, route: ApprovedRoute,
        key: str, deadline: float, recheck_fn: Callable[[], Any],
    ) -> _JobOutcome:
        packet = build_packet(options, PacketBuildContext(
            ready=ready_send, include_playbook=route.include_playbook, include_posture=route.include_posture,
        ))
        try:
            choice = await self._provider.structured_review(
                packet, route=route, key=key, client=self._get_client(), deadline=deadline, mono=self._mono,
            )
        except StructuredReviewTimeout:
            return _JobOutcome(status="unavailable", code="timeout")
        except StructuredReviewInvalidResponse:
            return _JobOutcome(status="unavailable", code="invalid_response")
        except StructuredReviewProviderError:
            return _JobOutcome(status="unavailable", code="provider_error")
        ready_post, err = await recheck_fn()
        if err is not None or ready_post is None:
            return err or _JobOutcome(status="changed")
        try:
            finding = validate_choice(choice, options, ready_post)
        except ChoiceChangedError:
            return _JobOutcome(status="changed")
        except InvalidChoiceError:
            return _JobOutcome(status="unavailable", code="invalid_response")
        if finding is None:
            return _JobOutcome(status="abstained", reason="model_abstained", limitations=ready_post.limitations)
        return _JobOutcome(status="reviewed", finding=finding, valid_until=ready_post.valid_until)

    async def _execute_locked(
        self, *, request: ChallengeRequest, expected: ExpectedRoute, initial_route: ApprovedRoute,
        initial_ready: ComparisonReadyResult, options: tuple, start_epoch: int, deadline: float,
        adapter: Any, db: Any, rs: Any, assessment: Any, checks: CatalogChecks, keys: dict[str, Any],
    ) -> _JobOutcome:
        async def _recheck():
            original_expiry = _parse_utc(initial_ready.valid_until)
            if original_expiry is None or self._now_utc() >= original_expiry:
                return None, _JobOutcome(status="changed")
            return await self._recheck_state(
                request, expected, initial_route, initial_ready.comparison_key, start_epoch, deadline,
                adapter=adapter, db=db, rs=rs, assessment=assessment, checks=checks,
            )
        ready_pre, err = await _recheck()
        if err is not None or ready_pre is None:
            return err or _JobOutcome(status="changed")
        key = await self._load_key(keys, initial_route.provider)
        if key is None:
            return _JobOutcome(status="unavailable", code="key_unavailable")
        ready_send, err = await _recheck()
        if err is not None or ready_send is None:
            return err or _JobOutcome(status="changed")
        return await self._dispatch_and_validate(options, ready_send, initial_route, key, deadline, _recheck)
