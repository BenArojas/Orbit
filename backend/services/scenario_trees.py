"""Scenario Tree service: links primary thesis plans to live-watched ready sub-plans."""
from __future__ import annotations

import asyncio
from contextlib import aclosing
from datetime import timedelta
from math import isfinite
from typing import AsyncIterator

from exceptions import IBKRError
from models.plan_engine import PlanDraft
from models.scenarios import (
    ScenarioBranchCreate,
    ScenarioNodeLiveState,
    ScenarioTreeCreate,
    ScenarioTreeLiveStatus,
)
from services.market_data_quality import ENTRY_ELIGIBLE_TYPES, QUOTE_MAX_AGE_SECONDS
from services.option_repricing import live_underlying_price, snapshot_option_live

_append_lock = asyncio.Lock()


def _validate_branch(branch: ScenarioBranchCreate) -> None:
    if not branch.label.strip() or branch.branch_kind == "primary":
        raise ValueError("Give each alternative a label and a non-primary role.")
    if (branch.trigger_price is None) != (branch.trigger_condition is None):
        raise ValueError("Choose both a price and its condition.")
    if branch.branch_kind in ("conditional", "on_reclaim") and branch.trigger_price is None:
        raise ValueError("A price condition is required for this alternative.")


def _validate_identity(draft: PlanDraft, conid: int, symbol: str) -> None:
    if draft.instrument == "stock":
        if draft.conid != conid:
            raise ValueError("Each plan must use the same underlying.")
        return
    identities = [source for source in (draft.option_anchor, draft.spread) if source is not None]
    if not identities or any(source.underlying_conid != conid or
                             source.underlying_symbol.upper() != symbol for source in identities):
        raise ValueError("Each option plan needs a matching underlying.")


def _scenario_quote(quote, now):
    source = getattr(quote, "market_data_type", "unknown")
    received = getattr(quote, "received_at", None)
    if source not in ENTRY_ELIGIBLE_TYPES or received is None:
        return source, None, None
    spot = live_underlying_price(quote, now)
    if spot is None or not isfinite(spot):
        return source, None, None
    return source, spot, received + timedelta(seconds=QUOTE_MAX_AGE_SECONDS)


def _node_triggered(condition: str | None, trigger_price: str | None, underlying_price: float | None) -> bool:
    if underlying_price is None or trigger_price is None:
        return False
    target = float(trigger_price)
    if condition == "above":
        return underlying_price >= target
    if condition == "below":
        return underlying_price <= target
    if condition == "at_level":
        return abs(underlying_price - target) <= max(abs(target) * 0.002, 0.5)
    return False


def _evaluate_node_surface(
    *, node: dict, parent_live: dict | None, order_status: str, option_live: dict | None, underlying_price: float | None,
) -> tuple[str, str | None]:
    if order_status not in ("not_submitted", "canceled", "guardrail_canceled"):
        return "submitted", f"Plan order status: {order_status}"
    if option_live and option_live.get("stop_alert"):
        return "stop_alert", "Underlying crossed your stop alert level."
    if node["branch_kind"] == "primary":
        trig = (option_live or {}).get("trigger_state")
        if trig == "triggered":
            return "ready_for_confirmation", "Primary trigger reached. Hold 0.4s to confirm."
        if trig == "near":
            return "near_trigger", "Approaching primary trigger level."
        return "watching", None
    parent_state = (parent_live or {}).get("trigger_state")
    if node["branch_kind"] == "on_target" and parent_state == "target_reached":
        return "ready_for_confirmation", "Primary target reached. Sub-plan ready for human confirmation."
    if node["branch_kind"] == "on_invalidation" and parent_state == "stop_alert":
        return "ready_for_confirmation", "Primary invalidated. Sub-plan ready for human confirmation."
    if _node_triggered(node.get("trigger_condition"), node.get("trigger_price"), underlying_price):
        return "ready_for_confirmation", f"Underlying reached branch trigger {node.get('trigger_price')}. Hold 0.4s to confirm."
    return "watching", None


class ScenarioTreeService:
    """Manages persistent Scenario Trees and live non-executing sub-plan surveillance."""

    def __init__(self, engine) -> None:
        self.engine = engine

    async def create(self, req: ScenarioTreeCreate) -> dict:
        symbol = req.underlying_symbol.strip().upper()
        if not req.name.strip() or not req.primary_label.strip() or not symbol:
            raise ValueError("Enter a scenario name, primary label and symbol.")
        ids = [req.primary_plan_id, *(b.plan_id for b in req.branches)]
        if len(set(ids)) != len(ids):
            raise ValueError("Use each plan only once in a scenario.")
        for branch in req.branches:
            _validate_branch(branch)
        await self._validate_plans(ids, req.underlying_conid, symbol)
        return await self.engine.db.create_scenario_tree(
            name=req.name.strip(), underlying_conid=req.underlying_conid, underlying_symbol=symbol,
            primary_plan_id=req.primary_plan_id, primary_label=req.primary_label.strip(),
            branches=[b.model_dump(mode="json") for b in req.branches], now=self.engine.now(),
        )

    async def _validate_plans(self, ids: list[str], conid: int, symbol: str) -> None:
        for plan_id in ids:
            draft = PlanDraft.model_validate((await self.engine.plan(plan_id))["draft"])
            _validate_identity(draft, conid, symbol)
        meta = await self.engine.db.get_cached_contract_metadata(conid)
        if not meta:
            try:
                meta = await self.engine.adapter.contract_metadata(conid)
            except (IBKRError, RuntimeError, TimeoutError, OSError) as exc:
                raise ValueError("Reconnect to verify the scenario underlying.") from exc
        if str((meta or {}).get("symbol") or "").upper() != symbol:
            raise ValueError("The symbol does not match the underlying contract.")

    async def add_branch(self, tree_id: str, branch: ScenarioBranchCreate) -> dict:
        tree = await self.get_tree(tree_id)
        if branch.parent_node_id is not None and not any(n["id"] == branch.parent_node_id for n in tree["nodes"]):
            raise ValueError("Parent node does not belong to this scenario tree")
        _validate_branch(branch)
        await self._validate_plans([branch.plan_id], tree["underlying_conid"], tree["underlying_symbol"])
        async with _append_lock:
            tree = await self.get_tree(tree_id)
            if any(n["plan_id"] == branch.plan_id for n in tree["nodes"]):
                raise ValueError("Use each plan only once in a scenario.")
            if len(tree["nodes"]) >= 7:
                raise ValueError("A scenario supports up to six alternatives.")
            return await self.engine.db.add_scenario_branch(tree_id, branch.model_dump(mode="json"), now=self.engine.now())

    async def list_trees(self) -> list[dict]:
        return await self.engine.db.scenario_trees()

    async def get_tree(self, tree_id: str) -> dict:
        tree = await self.engine.db.scenario_tree(tree_id)
        if tree is None:
            raise KeyError("Scenario tree not found")
        return tree

    async def delete_tree(self, tree_id: str) -> bool:
        if not await self.engine.db.delete_scenario_tree(tree_id):
            raise KeyError("Scenario tree not found")
        return True

    async def _node_live_state(self, node: dict, live_by_node_id: dict, spot: float | None, tree: dict) -> ScenarioNodeLiveState:
        plan = await self.engine.plan(node["plan_id"])
        draft = PlanDraft.model_validate(plan["draft"])
        ord_state = await self.engine.plan_order_status(node["plan_id"])
        opt_live = None
        if draft.instrument in ("option", "option_spread"):
            meta = await self.engine.adapter.contract_metadata(draft.conid)
            opt_live = await snapshot_option_live(self.engine, draft, meta)
        live_by_node_id[node["id"]] = opt_live
        surface, reason = _evaluate_node_surface(
            node=node, parent_live=live_by_node_id.get(node.get("parent_node_id") or ""),
            order_status=ord_state["status"], option_live=opt_live, underlying_price=spot,
        )
        try:
            _validate_identity(draft, tree["underlying_conid"], tree["underlying_symbol"])
        except ValueError as exc:
            surface, reason, opt_live = "inactive", str(exc), None
            live_by_node_id[node["id"]] = None
        if spot is None and surface in ("ready_for_confirmation", "near_trigger"):
            surface, reason = "inactive", "Waiting for a current underlying quote."
        return ScenarioNodeLiveState(
            node_id=node["id"], parent_node_id=node.get("parent_node_id"), plan_id=node["plan_id"], plan_revision=plan["revision"],
            label=node["label"], branch_kind=node["branch_kind"],
            surface_state=surface, surface_reason=reason, option_live=opt_live,
        )

    async def status(self, tree_id: str) -> ScenarioTreeLiveStatus:
        tree = await self.get_tree(tree_id)
        underlying_meta = await self.engine.adapter.contract_metadata(tree["underlying_conid"])
        underlying_quote = await self.engine.adapter.get_quote(tree["underlying_conid"], contract_info=underlying_meta)
        now = self.engine.now()
        source, spot, valid_until = _scenario_quote(underlying_quote, now)
        live_by_node_id: dict[str, dict | None] = {}
        node_states = [await self._node_live_state(node, live_by_node_id, spot, tree) for node in tree["nodes"]]
        if valid_until is not None and self.engine.now() >= valid_until:
            spot, valid_until = None, None
            for state in node_states:
                if state.surface_state in ("ready_for_confirmation", "near_trigger"):
                    state.surface_state, state.surface_reason = "inactive", "Quote expired. Refresh to check again."
        return ScenarioTreeLiveStatus(
            tree_id=tree["id"], name=tree["name"], underlying_conid=tree["underlying_conid"],
            underlying_symbol=tree["underlying_symbol"], underlying_price=spot, market_data_type=source, valid_until=valid_until,
            checked_at=now.isoformat(), nodes=node_states,
        )

    async def watch_stream(self, tree_id: str) -> AsyncIterator[dict]:
        tree = await self.get_tree(tree_id)
        pool = getattr(self.engine.adapter, "_quote_pool", None)
        owner = f"scenario:{tree_id}"
        pinned = await self._pin_tree_conids(tree, pool, owner)
        try:
            meta = await self.engine.adapter.contract_metadata(tree["underlying_conid"])
            async with aclosing(self.engine.adapter.watch_quotes(tree["underlying_conid"], contract_info=meta)) as ticks:
                yield (await self.status(tree_id)).model_dump(mode="json")
                async for _tick in ticks:
                    yield (await self.status(tree_id)).model_dump(mode="json")
        finally:
            if pool is not None:
                for conid in pinned:
                    pool.unpin(conid, owner=owner)

    async def _pin_tree_conids(self, tree: dict, pool, owner: str) -> list[int]:
        if pool is None:
            return []
        conids = {tree["underlying_conid"]}
        for node in tree["nodes"]:
            draft = PlanDraft.model_validate((await self.engine.plan(node["plan_id"]))["draft"])
            conids.add(draft.conid)
            if draft.spread is not None:
                conids.add(draft.spread.short_conid)
        pinned: list[int] = []
        for cid in conids:
            try:
                pool.pin(cid, await self.engine.adapter.contract_metadata(cid), owner=owner)
                pinned.append(cid)
            except Exception:
                continue
        return pinned
