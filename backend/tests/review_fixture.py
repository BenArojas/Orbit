"""Fake transport, real reconnect adapter and Review routes, temp SQLite only."""
import json
import socket
import sys
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.ideas_fixture import SECRET, fixture_app
from tests.test_phase1_data import FakeIB
from deps import get_db
from routers.review import router
from services.agent_privacy import SETTING_KEY
from services.tws_broker_adapter import TwsBrokerAdapter
from ib_async import Contract

ACCOUNT = "DU12345"


class ReviewBroker(FakeIB):
    def __init__(self):
        super().__init__()
        self.connected = False
        self.replay = []
        self.inventory = []

    async def connectAsync(self, *_args, **_kwargs):
        self.connected = True

    def disconnect(self):
        self.connected = False

    async def reqPositionsAsync(self):
        return self.inventory

    async def reqAllOpenOrdersAsync(self):
        return []

    async def reqExecutionsAsync(self):
        return self.replay * 2


async def seed_plan(db, stamp, conid, option=False):
    draft = {"conid": conid, "instrument": "option" if option else "stock", "entry": "2" if option else "10",
             "stop": None if option else "9", "targets": [] if option else ["12"], "risk_budget": "500",
             "horizon": "intraday", "playbook": "bo"}
    plan = await db.save_engine_plan(draft, now=stamp - timedelta(seconds=10))
    legs = [{"order_ref": f"{conid}:{key}", "conid": conid, "action": action, "role": key, "quantity": qty}
            for key, action, qty in (("entry", "BUY", 1), ("exit", "SELL", 1))]
    if not option:
        legs.append({**legs[0], "order_ref": f"{conid}:entry2", "role": "entry2"})
    await db.register_engine_orders(plan["id"], 1, legs, sha256(ACCOUNT.encode()).hexdigest())
    await db.record_engine_event("manage:" + plan["id"], plan["id"], "stop_tightened", {"at": stamp.isoformat()})


def fill(conid, side, price, key, stamp, fee="1.00"):
    ref = f"{conid}:{key}"
    contract = Contract(conId=conid, symbol={1: "NVDA", 2: "OPT", 3: "OTHER"}[conid],
                        secType="OPT" if conid == 2 else "STK", currency="USD")
    execution = NS(execId=ref, acctNumber=ACCOUNT, shares=1, price=price, side=side, orderId=0,
                   permId=0, orderRef=ref, time=stamp)
    report = NS(execId=ref if fee else "", commission=float(fee or 0), currency="USD", realizedPNL=0)
    return NS(contract=contract, execution=execution, commissionReport=report)


async def reconnect(adapter, broker, stage, stamp):
    broker.inventory = []
    broker.replay = []
    if stage != "baseline":
        broker.inventory = [NS(account=ACCOUNT, contract=Contract(conId=key, symbol=symbol), position=qty)
                            for key, symbol, qty in ((1, "NVDA", 1), (3, "OTHER", 4))]
        broker.replay = [fill(1, "BOT", 10, "entry", stamp), fill(2, "BOT", 2, "entry", stamp),
                         fill(1, "BOT", 11, "manual", stamp), fill(2, "SLD", 1.5, "exit", stamp),
                         fill(1, "SLD", 14, "exit", stamp, None if stage == "pending" else "1.00")]
    await adapter.disconnect()
    await adapter.connect("127.0.0.1", 4002, 1)
    assert adapter.is_connected()


def app(path):
    application = fixture_app(path)
    db = application.dependency_overrides[get_db]()
    broker, adapter = ReviewBroker(), TwsBrokerAdapter()
    adapter._ib = broker
    adapter.attach_storage(db)
    application.state.tws_adapter = adapter
    application.include_router(router)

    @application.post("/fixture/review/{stage}")
    async def control(stage: str):
        stamp = datetime.now(timezone.utc)
        if stage == "baseline":
            await seed_plan(db, stamp, 1)
            await seed_plan(db, stamp, 2, option=True)
        else:
            existing = await db.broker_executions()
            if existing:
                stamp = datetime.fromisoformat(existing[0]["executed_at"])
        await reconnect(adapter, broker, stage, stamp)
        return {"connected": True}

    @application.post("/fixture/memory/{level}")
    async def memory(level: int):
        await db.set_setting(SETTING_KEY, json.dumps({"memory_level": level}))
        return {"level": level}

    @application.post("/fixture/account/{account_id}/{port}")
    async def switch_account(account_id: str, port: int):
        broker.managedAccounts = lambda: [account_id]
        broker.inventory = []
        broker.replay = []
        await adapter.disconnect()
        await adapter.connect("127.0.0.1", port, 1)
        return {"connected": adapter.is_connected(), "mode": adapter.account_mode()}

    return application


if __name__ == "__main__":
    import uvicorn
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    print(json.dumps({"port": sock.getsockname()[1]}), flush=True)
    uvicorn.run(app(sys.argv[1]), log_level="error", access_log=False, loop="asyncio", fd=sock.fileno())
