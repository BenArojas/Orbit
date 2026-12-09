"""Isolated Phase 6 Live browser fixture; fake paper broker only, no real IBKR transport."""
import json
import socket
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace as NS

from fastapi import Body

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ideas_fixture import fixture_app
from test_plan_engine import NOW
from test_phase6_live import LiveBroker
from routers.plan_engine import engine
from services.plan_engine import PlanEngine
from deps import get_db


def app(path):
    application = fixture_app(path)
    db = application.dependency_overrides[get_db]()
    broker = LiveBroker()
    broker.quote.bid, broker.quote.ask, broker.quote.last = 18.88, 18.89, 18.89
    service = PlanEngine(db, broker, now=lambda: NOW)
    application.dependency_overrides[engine] = lambda: service
    state = {"plan_id": None, "legs": []}

    def broker_status(_api_server_available):
        return {"connected": broker.connected, "adapter_state": "connected" if broker.connected else "disconnected",
                "connected_port": 4002 if broker.connected else None, "account_mode": "paper",
                "api_server_available": broker.connected, "kill_switch_active": False,
                "reconciliation_summary": {"position_count": len(broker.positions),
                                           "open_order_count": len(broker.open_orders), "unmanaged_order_count": 0}}

    application.state.tws_adapter = NS(get_status=broker_status)

    @application.post("/fixture/live/seed")
    async def seed_live():
        draft = {
            "conid": 1, "instrument": "stock", "entry": "18.90", "trigger": "18.85",
            "stop": "18.05", "targets": ["19.85", "20.85"], "risk_budget": "500", "horizon": "intraday",
        }
        plan = await db.save_engine_plan(draft, now=NOW)
        pid = plan["id"]
        sub = await service.submit(pid, 1, "fixture-live-seed-01")
        legs = sub["legs"]
        state["plan_id"], state["legs"] = pid, legs
        lot0_entry = legs[0]["order_ref"]
        await db.record_broker_execution("fx-fill-1", {
            "execution_id": "fx-fill-1", "order_ref": lot0_entry, "conid": 1, "account": "DU123456",
            "quantity": "294", "price": "18.86", "side": "BOT", "currency": "USD",
            "executed_at": (NOW - timedelta(minutes=10)).isoformat(),
        })
        await db.record_broker_commission("fx-fill-1", {"amount": "1.00", "currency": "USD"})
        broker.open_orders = [o for o in broker.open_orders if o.order_ref != lot0_entry]
        broker.positions = [
            NS(conid=1, symbol="IREN", position=294, avg_cost=18.86, market_price=19.40, market_value=5703.6,
               unrealized_pnl=158.76, daily_pnl=158.76, sec_type="STK", multiplier="1", expiry=None, right=None, strike=None),
            NS(conid=10, symbol="NVDA", position=40, avg_cost=121.30, market_price=182.40, market_value=7296.0,
               unrealized_pnl=2444.0, daily_pnl=102.0, sec_type="STK", multiplier="1", expiry=None, right=None, strike=None),
            NS(conid=20, symbol="PLTR", position=2, avg_cost=310.0, market_price=1.85, market_value=370.0,
               unrealized_pnl=-250.0, daily_pnl=-52.0, sec_type="OPT", multiplier="100", expiry="20261121", right="C", strike=80.0),
        ]
        broker.open_orders.extend([
            NS(order_id=801, conid=10, symbol="NVDA", side="BUY", quantity=5.0, order_type="LMT", lmt_price=170.0,
               stop_price=None, status="Submitted", parent_id=None, oca_group=None, order_ref="MANUAL:BUY"),
            NS(order_id=802, conid=10, symbol="NVDA", side="SELL", quantity=40.0, order_type="STP", lmt_price=None,
               stop_price=160.0, status="PreSubmitted", parent_id=None, oca_group=None, order_ref="MANUAL:STOP"),
        ])
        broker.quote.bid, broker.quote.ask, broker.quote.last = 19.38, 19.42, 19.40
        return {"plan_id": pid}

    @application.post("/fixture/live/trigger-t1")
    async def trigger_t1():
        legs = state["legs"]
        # Fill 100 shares on lot1_entry and target 1 (294 shares) so 100 remain open with Target 1 fork active.
        await db.record_broker_execution("fx-fill-2", {
            "execution_id": "fx-fill-2", "order_ref": legs[4]["order_ref"], "conid": 1, "account": "DU123456",
            "quantity": "100", "price": "18.86", "side": "BOT", "currency": "USD",
            "executed_at": (NOW - timedelta(minutes=6)).isoformat(),
        })
        await db.record_broker_commission("fx-fill-2", {"amount": "0.50", "currency": "USD"})
        await db.record_broker_execution("fx-t1", {
            "execution_id": "fx-t1", "order_ref": legs[1]["order_ref"], "conid": 1, "account": "DU123456",
            "quantity": "294", "price": "19.85", "side": "SLD", "currency": "USD",
            "executed_at": (NOW - timedelta(minutes=2)).isoformat(),
        })
        await db.record_broker_commission("fx-t1", {"amount": "1.00", "currency": "USD"})
        for p in broker.positions:
            if p.conid == 1:
                p.position = 100
        return {"ok": True}

    @application.post("/fixture/live/control")
    async def control(payload: dict = Body(default={})):
        if "connected" in payload:
            broker.connected = bool(payload["connected"])
        if payload.get("unmatched"):
            await db.record_broker_execution("fx-ext-1", {
                "execution_id": "fx-ext-1", "order_ref": "OUTSIDE", "conid": 10, "account": "DU123456",
                "quantity": "1", "price": "180.00", "side": "SLD", "currency": "USD", "executed_at": NOW.isoformat(),
            })
        return {
            "connected": broker.connected,
            "positions": [p.conid for p in broker.positions],
            "modified_stops": len(broker.modified_stops),
        }

    return application


if __name__ == "__main__":
    import uvicorn
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    print(json.dumps({"port": sock.getsockname()[1]}), flush=True)
    uvicorn.run(app(sys.argv[1]), log_level="error", access_log=False, loop="asyncio", fd=sock.fileno())
