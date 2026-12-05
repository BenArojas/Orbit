"""Scenario Tree service: links primary thesis plans to live-watched ready sub-plans."""
from __future__ import annotations

from contextlib import aclosing
from typing import AsyncIterator

from models.plan_engine import PlanDraft
from models.scenarios import (
    ScenarioBranchCreate,
    ScenarioNodeLiveState,
    ScenarioTreeCreate,
    ScenarioTreeLiveStatus,
)
from services.option_repricing import live_underlying_price, snapshot_option_live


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
        await self.engine.plan(req.primary_plan_id)
        for branch in req.branches:
            await self.engine.plan(branch.plan_id)
        return await self.engine.db.create_scenario_tree(
            name=req.name, underlying_conid=req.underlying_conid, underlying_symbol=req.underlying_symbol,
            primary_plan_id=req.primary_plan_id, primary_label=req.primary_label,
            branches=[b.model_dump(mode="json") for b in req.branches], now=self.engine.now(),
        )

    async def add_branch(self, tree_id: str, branch: ScenarioBranchCreate) -> dict:
        await self.engine.plan(branch.plan_id)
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

    async def _node_live_state(self, node: dict, live_by_node_id: dict, spot: float | None) -> ScenarioNodeLiveState:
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
        return ScenarioNodeLiveState(
            node_id=node["id"], parent_node_id=node.get("parent_node_id"), plan_id=node["plan_id"],
            label=node["label"], branch_kind=node["branch_kind"],
            surface_state=surface, surface_reason=reason, option_live=opt_live,
        )

    async def status(self, tree_id: str) -> ScenarioTreeLiveStatus:
        tree = await self.get_tree(tree_id)
        underlying_meta = await self.engine.adapter.contract_metadata(tree["underlying_conid"])
        underlying_quote = await self.engine.adapter.get_quote(tree["underlying_conid"], contract_info=underlying_meta)
        now = self.engine.now()
        spot = live_underlying_price(underlying_quote, now)
        live_by_node_id: dict[str, dict | None] = {}
        node_states = [await self._node_live_state(node, live_by_node_id, spot) for node in tree["nodes"]]
        return ScenarioTreeLiveStatus(
            tree_id=tree["id"], name=tree["name"], underlying_conid=tree["underlying_conid"],
            underlying_symbol=tree["underlying_symbol"], underlying_price=spot,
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
