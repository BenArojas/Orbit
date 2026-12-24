from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timezone

from domain.agent_handoff import review_answer
from models.agent_review import ReviewSelection, ReviewSnapshot, SetupSelection
from models.agent_runtime import AgentReply, CritiqueResponse
from services.agent_chat_history import answered_turn, attach_review_history, review_scope
from services.agent_model_catalog import model_readiness
from services.agent_privacy import load_settings, review_payload
from services.agent_provider import ProviderUnavailable
from services.comparison_registry import extract_scope_guard

_SECRET = secrets.token_bytes(32)
_STRUCTURAL_GRACE_MS = 90_000
_CHANGED = "The review data updated. Click Refresh to check the latest findings."
_UNAVAILABLE = "Explanation unavailable right now. Your local findings remain above."


def _current_utc(state) -> datetime:
    reg = getattr(getattr(getattr(state, "tws_adapter", None), "_discovery_evidence", None), "comparisons", None)
    now_fn = getattr(reg, "_now_utc", None)
    return now_fn().astimezone(timezone.utc) if callable(now_fn) else datetime.now(timezone.utc)


def _scope(state):
    adapter = state.tws_adapter
    return extract_scope_guard(adapter), getattr(adapter, "_connection_id", None), getattr(state, "agent_review_epoch", 0)


def _changed():
    return ReviewSnapshot(status="changed", label="Review changed")


async def _resolve(selection, state, db):
    if isinstance(selection, SetupSelection):
        from services.agent_setup_review import resolve_setup

        return await resolve_setup(
            selection, db=db, adapter=state.tws_adapter, rs=state.rs_leaders, assessment=state.market_assessment,
        )
    from services.agent_plan_review import resolve_plan_review

    return await resolve_plan_review(selection, db=db, adapter=state.tws_adapter)


def _token(selection, snapshot, scope, settings, generation, deadline: int) -> str:
    exact_payload = json.dumps([
        selection.model_dump(mode="json"), snapshot.fingerprint, scope, settings.model_dump(mode="json"),
        generation, deadline, [(f.code, f.severity, f.facts, f.node_id) for f in snapshot.findings],
    ], sort_keys=True, default=str).encode()
    exact_sig = hmac.new(_SECRET, exact_payload, hashlib.sha256).hexdigest()
    if isinstance(selection, SetupSelection):
        structural_findings = [
            (f.code, f.severity, f.facts, f.node_id)
            for f in snapshot.findings
            if not f.code.startswith("setup_price_distance")
        ]
        struct_payload = json.dumps([
            "structural", selection.model_dump(mode="json", exclude={"snapshot_id"}),
            scope, settings.model_dump(mode="json"), generation, structural_findings,
        ], sort_keys=True, default=str).encode()
        struct_sig = hmac.new(_SECRET, struct_payload, hashlib.sha256).hexdigest()
    else:
        struct_sig = exact_sig
    return f"{deadline:016x}{exact_sig[:24]}{struct_sig[:24]}"


def _matches_expected(selection, expected: str, exact_token: str, exp_deadline: int, now_ms: float) -> bool:
    if (not exp_deadline or exp_deadline > now_ms) and hmac.compare_digest(expected, exact_token):
        return True
    if not isinstance(selection, SetupSelection):
        return False
    within_grace = not exp_deadline or (now_ms - exp_deadline <= _STRUCTURAL_GRACE_MS)
    return within_grace and len(expected) == 64 and hmac.compare_digest(expected[40:], exact_token[40:])


async def resolve_review(selection: ReviewSelection, *, state, db, checks, expected=None) -> ReviewSnapshot:
    scope = _scope(state)
    settings = await load_settings(db)
    generation = checks.generation(settings.connection.provider)
    snapshot = await _resolve(selection, state, db)
    if (settings != await load_settings(db) or _scope(state) != scope
            or checks.generation(settings.connection.provider) != generation):
        return _changed()
    if snapshot.status != "ready":
        return _changed() if expected else snapshot
    if not snapshot.findings or not snapshot.fingerprint:
        return _changed()
    now = _current_utc(state)
    if snapshot.valid_until and snapshot.valid_until <= now:
        return _changed()
    now_ms = now.timestamp() * 1000
    fresh_deadline = int(snapshot.valid_until.timestamp() * 1000) if snapshot.valid_until else 0
    if expected:
        exp_deadline = int(expected[:16], 16)
        candidate = _token(selection, snapshot, scope, settings, generation, exp_deadline)
        if not _matches_expected(selection, expected, candidate, exp_deadline, now_ms):
            return _changed()
        if exp_deadline and exp_deadline <= now_ms:
            return snapshot.model_copy(update={"review_id": _token(selection, snapshot, scope, settings, generation, fresh_deadline)})
        return snapshot.model_copy(update={"review_id": expected})
    return snapshot.model_copy(update={"review_id": _token(selection, snapshot, scope, settings, generation, fresh_deadline)})


async def local_review(selection, *, state, db, checks):
    snapshot = await resolve_review(selection, state=state, db=db, checks=checks)
    return CritiqueResponse(
        status="unavailable" if snapshot.status in {"changed", "unavailable"} else "local_only",
        target_label=snapshot.label, content=snapshot.findings[0].title if snapshot.findings else snapshot.label,
        review=snapshot, checks=[], shared_positions=False, used_memory=False,
    )


async def revalidate_review(value, *, state, db, checks):
    snapshot = await resolve_review(value.selection, state=state, db=db, checks=checks, expected=value.review_id)
    if snapshot.status != "ready" or not snapshot.review_id:
        return None
    connection = value.connection
    if model_readiness(connection, checks.for_selection(connection)).state == "unavailable":
        return None
    return snapshot


def _reject_changed():
    return AgentReply(status="unavailable", content=_CHANGED, review=_changed())


async def _explain(value, *, state, db, checks):
    connection = value.connection
    if connection != (await load_settings(db)).connection:
        return _reject_changed()
    if not await revalidate_review(value, state=state, db=db, checks=checks):
        return _reject_changed()
    key = await state.agent_keys[connection.provider].load()
    if not key:
        return AgentReply(status="unavailable", content=_UNAVAILABLE)
    snapshot = await revalidate_review(value, state=state, db=db, checks=checks)
    if snapshot is None:
        return _reject_changed()
    data = review_payload(value.selection.kind, snapshot, value.message.replace(key, "[redacted]"), value.controls)
    if data is None:
        return AgentReply(status="unavailable", content=_UNAVAILABLE)
    scope = review_scope(value, key)
    data = attach_review_history(data, value, scope)
    async with asyncio.timeout(10):
        result = await state.agent_provider.run("review", {"input": data}, key=key, connection=connection)
    latest = await revalidate_review(value, state=state, db=db, checks=checks)
    if not latest:
        return _reject_changed()
    if result.calls or not result.text.strip():
        raise ProviderUnavailable
    text, action = review_answer(result.text, value.controls, latest)
    reply = answered_turn(scope, value, text.replace(key, "[redacted]"), key)
    return reply.model_copy(update={"review": latest, "action": action})


class ForegroundReview:
    def __init__(self):
        self.task = None
        self.identity = None
        self.waiters = 0

    async def explain(self, value, *, state, db, checks):
        identity = value.model_dump_json()
        if self.task is None or self.task.done() or self.identity != identity:
            if self.task and not self.task.done():
                self.task.cancel()
            self.task = asyncio.create_task(_explain(value, state=state, db=db, checks=checks))
            self.identity = identity
            self.waiters = 0
        current = self.task
        self.waiters += 1
        try:
            reply = await asyncio.shield(current)
            return reply if self.task is current else _reject_changed()
        except asyncio.CancelledError:
            if self.task is not current:
                return _reject_changed()
            raise
        finally:
            if self.task is current:
                self.waiters -= 1
                if not self.waiters:
                    current.cancel()
                    self.task = self.identity = None
