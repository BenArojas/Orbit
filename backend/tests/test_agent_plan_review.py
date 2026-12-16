from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from models.agent_review import PlanSelection, ScenarioSelection
from services.agent_plan_review import resolve_plan_review
from services.db import DatabaseService


NOW = datetime(2026, 12, 14, 16, tzinfo=timezone.utc)
STOCK = {
    "conid": 101, "entry": "100", "stop": "95", "trigger": "98",
    "targets": ["105", "110"], "risk_budget": "50",
}


class LocalAdapter:
    def __init__(self, price=None, observed_at=NOW):
        self.price = price
        self.observed_at = observed_at
        self._quote_pool = self

    def get_warm(self, conid):
        if conid != 101 or self.price is None:
            return None
        return SimpleNamespace(last=self.price, received_at=self.observed_at, market_data_type="live")

    def is_connected(self):
        return True

    def connected_account_id(self):
        return "TEST_ACCOUNT"

    def account_mode(self):
        return "paper"


class Store:
    def __init__(self, draft, *, revision=1, metadata=None, bindings=None):
        self.record = {"id": "test-plan", "revision": revision, "draft": draft}
        self.metadata = metadata or {101: {"symbol": "TEST", "secType": "STK", "currency": "USD", "min_tick": "0.01"}}
        self.bindings = bindings or {}

    async def engine_plan(self, plan_id):
        return self.record if self.record["id"] == plan_id else None

    async def engine_plan_review_bindings(self, ids):
        return {plan_id: self.bindings[plan_id] for plan_id in ids if plan_id in self.bindings}

    async def get_cached_contract_metadata(self, conid):
        return self.metadata.get(conid)

    async def get_cached_catalyst(self, conid):
        return None


def _codes(snapshot):
    return {item.code: item for item in snapshot.findings}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "description"),
    [({}, "Long stock entry 100, stop 95"), (
        {"direction": "short", "stop": "105", "trigger": "102", "targets": ["95", "90"]},
        "Short stock entry 100, stop 105",
    )],
)
async def test_plan_review_uses_directional_prices_and_reports_gaps(changes, description):
    selection = PlanSelection(kind="plan", plan_id="test-plan", revision=1)
    db = Store(STOCK | changes)
    result = await resolve_plan_review(selection, db=db, adapter=LocalAdapter(), now=NOW)
    findings = _codes(result)
    assert result.status == "ready"
    assert description in findings["plan_mechanics"].detail
    assert "10 units × $5 = $50" in findings["planned_risk"].detail
    assert "quote_unknown" in findings
    assert "earnings_unknown" in findings
    db.record["revision"] += 1
    assert (await resolve_plan_review(selection, db=db, adapter=LocalAdapter(), now=NOW)).status == "changed"


@pytest.mark.asyncio
async def test_two_unit_spread_uses_verified_net_debit_once_and_separates_invalidation():
    option = {
        "secType": "OPT", "currency": "USD", "symbol": "TEST",
        "expiry": "20270219", "multiplier": "100", "right": "C",
    }
    metadata = {201: option | {"strike": "100"}, 202: option | {"strike": "105"}}
    spread = {
        "conid": 201, "instrument": "option_spread", "risk_budget": "300", "entry": "1.50",
        "spread": {"spread_type": "bull_call", "long_conid": 201, "short_conid": 202, "right": "C",
                   "underlying_conid": 101, "underlying_symbol": "TEST", "expiry": "20270219",
                   "long_strike": "100", "short_strike": "105"},
        "option_anchor": {"underlying_conid": 101, "underlying_symbol": "TEST", "direction": "up",
                          "trigger_price": "100", "trigger_condition": "above", "target_price": "105",
                          "stop_price": "95"},
    }
    db = Store(spread, metadata=metadata)
    selection = PlanSelection(kind="plan", plan_id="test-plan", revision=1)
    review = await resolve_plan_review(selection, db=db, adapter=LocalAdapter(100), now=NOW)
    assert "2 units × $150.00 = $300.00" in _codes(review)["planned_risk"].detail
    assert "Invalidation at 95" in _codes(review)["underlying_invalidation"].detail
    del metadata[202]
    unverified = await resolve_plan_review(selection, db=db, adapter=LocalAdapter(100), now=NOW)
    assert "size_unverified" in _codes(unverified)


@pytest.mark.asyncio
async def test_bound_plan_from_another_scope_is_unavailable():
    db = Store(STOCK, bindings={"test-plan": "different-hash"})
    selection = PlanSelection(kind="plan", plan_id="test-plan", revision=1)
    for adapter in (LocalAdapter(), None):
        result = await resolve_plan_review(selection, db=db, adapter=adapter, now=NOW)
        assert result.status == "unavailable"
        assert "plan_mechanics" not in _codes(result)


async def _save_scenario(db):
    drafts = [STOCK | {"risk_budget": budget} for budget in ("50", "75", "90")]
    plans = [await db.save_engine_plan(draft, now=NOW) for draft in drafts]
    branches = [
        {"plan_id": plan["id"], "label": condition, "trigger_condition": condition, "trigger_price": "96"}
        for plan, condition in zip(plans[1:], ("below", "above"), strict=True)
    ]
    tree = await db.create_scenario_tree(name="Scenario", underlying_conid=101, underlying_symbol="TEST",
                                         primary_plan_id=plans[0]["id"], primary_label="Primary", branches=branches, now=NOW)
    selection = ScenarioSelection(kind="scenario", scenario_tree_id=tree["id"], updated_at=tree["updated_at"],
                                  revisions={plan["id"]: plan["revision"] for plan in plans})
    return selection, tree, plans


@pytest.mark.asyncio
async def test_scenario_matches_inclusive_conditions_and_expires_after_restart(tmp_path):
    path = str(tmp_path / "review.db")
    db = DatabaseService(path)
    await db.initialize()
    try:
        selection, tree, plans = await _save_scenario(db)
    finally:
        await db.close()
    db = DatabaseService(path)
    await db.initialize()
    try:
        adapter = LocalAdapter(96)
        overlap = await resolve_plan_review(selection, db=db, adapter=adapter, now=NOW)
        assert overlap.status == "ready"
        assert overlap.valid_until == NOW + timedelta(seconds=5)
        assert "scenario_overlap" in _codes(overlap)
        by_node = {item.node_id: item for item in overlap.findings if item.node_id}
        assert "$75" in by_node[tree["nodes"][1]["id"]].detail
        assert "$90" in by_node[tree["nodes"][2]["id"]].detail
        adapter.price = 97
        separate = await resolve_plan_review(selection, db=db, adapter=adapter, now=NOW)
        assert "scenario_overlap" not in _codes(separate)
        assert "price_unmatched" in next(item.facts for item in separate.findings if item.node_id == tree["nodes"][1]["id"])
        assert separate.fingerprint != overlap.fingerprint
        adapter.price = 98
        newer_tick = await resolve_plan_review(selection, db=db, adapter=adapter, now=NOW)
        assert newer_tick.fingerprint == separate.fingerprint
        expired = await resolve_plan_review(selection, db=db, adapter=adapter, now=NOW + timedelta(seconds=6))
        assert expired.status == "insufficient"
        assert "quote_unknown" in _codes(expired)
        assert all("price_unknown" in item.facts for item in expired.findings if item.node_id)
        child = plans[1]
        await db.save_engine_plan(child["draft"] | {"risk_budget": "60"}, plan_id=child["id"], based_on=1, now=NOW)
        assert (await resolve_plan_review(selection, db=db, adapter=adapter, now=NOW)).status == "changed"
    finally:
        await db.close()


@pytest.mark.parametrize(("price", "matches"), [(95.49, False), (95.5, True), (96.5, True), (96.51, False)])
def test_scenario_at_level_uses_inclusive_minimum_band(price, matches):
    from domain.agent_review import ScenarioBranch, evaluate_scenario
    from models.plan_engine import PlanDraft

    branch = ScenarioBranch("near-level", "conditional", "root", "at_level", "96", PlanDraft.model_validate(STOCK))
    result = evaluate_scenario((branch,), price=price, now=NOW)
    assert ("price_match" in result[0].facts) == matches
