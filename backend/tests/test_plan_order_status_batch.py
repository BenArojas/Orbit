"""Equivalence and query-scaling tests for batched plan_order_statuses."""
import json
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from types import SimpleNamespace as NS

from services.db import DatabaseService
from services.plan_engine import PlanEngine

NOW = datetime(2026, 11, 13, 15, 0, tzinfo=timezone.utc)
ACCOUNT = "DU123456"
ACCOUNT_HASH = sha256(ACCOUNT.encode()).hexdigest()


class StubBroker:
    def __init__(self, *, connected: bool = True, open_orders=(), positions=()):
        self.connected = connected
        self._open_orders = list(open_orders)
        self._positions = list(positions)

    def is_connected(self) -> bool:
        return self.connected

    def assert_paper_identity(self) -> str:
        return ACCOUNT

    async def flush_storage(self):
        pass

    def get_reconciliation(self):
        return NS(open_orders=self._open_orders, positions=self._positions)


class CountingDb(DatabaseService):
    def __init__(self, db_path: str):
        super().__init__(db_path)
        self.read_locks = 0

    async def _run_read(self, fn):
        self.read_locks += 1
        return await super()._run_read(fn)


async def _seed_plan(db, pid: str, *, instrument: str = "stock", submitted: bool = True, conid: int = 1):
    if instrument == "option":
        draft = {"conid": conid, "instrument": "option", "entry": "2.50", "risk_budget": "500", "horizon": "swing"}
    else:
        draft = {
            "conid": conid, "instrument": "stock", "entry": "100.00", "trigger": "99.90",
            "stop": "95.00", "targets": ["110.00"], "risk_budget": "500", "horizon": "swing",
        }
    await db.save_engine_plans_atomic([(pid, None, draft)], now=NOW)
    entry_ref = f"orbit-{pid}-entry"
    target_ref = f"orbit-{pid}-target"
    entry_leg = {"order_ref": entry_ref, "role": "entry", "action": "BUY", "quantity": "10", "conid": conid}
    target_leg = {"order_ref": target_ref, "role": "target", "action": "SELL", "quantity": "10", "conid": conid}
    if submitted:
        await db.execute("INSERT INTO engine_bindings VALUES (?, ?)", (pid, ACCOUNT_HASH))
    await db.execute("INSERT INTO engine_orders VALUES (?, ?, 1, ?, ?)", (entry_ref, pid, json.dumps(entry_leg), int(submitted)))
    await db.execute("INSERT INTO engine_orders VALUES (?, ?, 1, ?, ?)", (target_ref, pid, json.dumps(target_leg), int(submitted)))
    return entry_ref, target_ref


async def test_batch_matches_single_status_across_states(tmp_path):
    db = CountingDb(str(tmp_path / "batch.db"))
    await db.initialize()

    await _seed_plan(db, "p-unsub", submitted=False, conid=10)
    armed_ref, _ = await _seed_plan(db, "p-armed", conid=11)
    partial_ref, _ = await _seed_plan(db, "p-partial", conid=12)
    open_ref, _ = await _seed_plan(db, "p-open", conid=13)
    closed_ref, closed_tgt = await _seed_plan(db, "p-closed", conid=14)
    await _seed_plan(db, "p-canceled", conid=15)
    await db.record_engine_event("ev-sub-c", "p-canceled", "submission", {"status": "submitted", "revision": 1})
    await db.record_engine_event("ev-can-c", "p-canceled", "entry_canceled", {"reason": "owner_cancel"})
    await _seed_plan(db, "p-guard", conid=16)
    await db.record_engine_event("ev-sub-g", "p-guard", "submission", {"status": "submitted", "revision": 1})
    await db.record_engine_event("ev-can-g", "p-guard", "guardrail_canceled", {"guardrail_reasons": ["daily_loss"]})
    await _seed_plan(db, "p-interrupted", conid=17)
    await db.record_engine_event("ev-sub-i", "p-interrupted", "submission", {"status": "interrupted", "revision": 1})
    await _seed_plan(db, "p-inactive", conid=18)
    opt_ref, _ = await _seed_plan(db, "p-option", instrument="option", conid=19)

    for eid, ref, conid, side, qty in (
        ("e1", partial_ref, 12, "BOT", "4"),
        ("e2", open_ref, 13, "BOT", "10"),
        ("e3", closed_ref, 14, "BOT", "10"),
        ("e4", closed_tgt, 14, "SLD", "10"),
        ("e5", opt_ref, 19, "BOT", "10"),
    ):
        await db.record_broker_execution(eid, {
            "execution_id": eid, "order_ref": ref, "conid": conid, "quantity": qty,
            "price": "100.00", "side": side, "account": ACCOUNT, "currency": "USD",
            "sec_type": "OPT" if conid == 19 else "STK",
            "executed_at": (NOW - timedelta(minutes=5)).isoformat(),
        })

    open_orders = [
        NS(order_id=1, order_ref=armed_ref, status="Submitted", side="BUY", quantity="10", order_type="STP LMT", conid=11, account=ACCOUNT),
        NS(order_id=2, order_ref=partial_ref, status="Submitted", side="BUY", quantity="6", order_type="STP LMT", conid=12, account=ACCOUNT),
    ]
    connected_engine = PlanEngine(db, StubBroker(connected=True, open_orders=open_orders), now=lambda: NOW)
    plans = await db.engine_plans()

    assert await connected_engine.plan_order_statuses([]) == {}
    batch = await connected_engine.plan_order_statuses(plans)
    single = {plan["id"]: await connected_engine.plan_order_status(plan["id"]) for plan in plans}
    assert batch == single
    assert batch["p-unsub"]["status"] == "not_submitted"
    assert batch["p-armed"]["status"] == "armed"
    assert batch["p-partial"]["status"] == "partially_filled"
    assert batch["p-open"]["status"] == "open"
    assert batch["p-closed"]["status"] == "closed"
    assert batch["p-canceled"]["status"] == "canceled"
    assert batch["p-guard"]["status"] == "guardrail_canceled"
    assert batch["p-interrupted"]["status"] == "interrupted"
    assert batch["p-inactive"]["status"] == "inactive"

    disc_engine = PlanEngine(db, StubBroker(connected=False), now=lambda: NOW)
    disc_batch = await disc_engine.plan_order_statuses(plans)
    disc_single = {plan["id"]: await disc_engine.plan_order_status(plan["id"]) for plan in plans}
    assert disc_batch == disc_single
    assert disc_batch["p-unsub"]["status"] == "not_submitted"
    assert disc_batch["p-open"]["status"] == "disconnected_at_broker"

    guard_report = await disc_engine.enforce_armed_guardrails()
    assert guard_report["connected"] is False
    assert "p-open" in guard_report["disconnected_plans"]
    assert "p-unsub" not in guard_report["disconnected_plans"]
    await db.close()


async def test_batch_heals_interrupted_submission_and_uses_constant_reads(tmp_path):
    db = CountingDb(str(tmp_path / "heal.db"))
    await db.initialize()
    open_orders = []
    for i in range(25):
        pid = f"p-{i:02d}"
        entry_ref, _ = await _seed_plan(db, pid, conid=100 + i)
        if i == 0:
            await db.record_engine_event("ev-heal", pid, "submission", {"status": "interrupted", "revision": 1})
            open_orders.append(NS(
                order_id=99, order_ref=entry_ref, status="Submitted",
                side="BUY", quantity="10", order_type="STP LMT", conid=100, account=ACCOUNT,
            ))

    service = PlanEngine(db, StubBroker(connected=True, open_orders=open_orders), now=lambda: NOW)
    plans = await db.engine_plans()
    db.read_locks = 0
    statuses = await service.plan_order_statuses(plans)
    assert db.read_locks == 2  # 1 batched orders+events read, 1 broker_executions read
    assert statuses["p-00"]["status"] == "armed"
    events = await db.engine_plan_events("p-00")
    assert events[-1]["payload"]["status"] == "reconciled_submitted"
    await db.close()
