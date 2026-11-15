"""Isolated Plans browser fixture; no real broker transport or order methods."""
import json
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ideas_fixture import fixture_app
from test_plan_engine import Broker, NOW
from routers.plan_engine import engine
from services.plan_engine import PlanEngine
from deps import get_db
from deps import require_ibkr_auth
from routers import options


class PlansBroker(Broker):
    async def contract_metadata(self, conid):
        if conid in (2, 3):
            return {"secType": "OPT", "currency": "USD", "min_tick": .01, "multiplier": "100",
                    "right": "C" if conid == 2 else "P", "expiry": "20261218", "strike": 20, "symbol": "NVDA"}
        return {**await super().contract_metadata(conid), "symbol": "NVDA"}


class OptionData:
    async def option_expirations(self, symbol, conid):
        return ["20261218"]

    async def option_strikes(self, conid, month):
        return {"call": [20], "put": [20]}

    async def option_contract_info(self, conid, month, strike, right):
        return [{"conid": 2 if right == "C" else 3, "symbol": "NVDA", "right": right}]

    async def snapshot(self, **kwargs):
        return []


def app(path):
    application = fixture_app(path)
    db = application.dependency_overrides[get_db]()
    broker = PlansBroker()
    application.dependency_overrides[engine] = lambda: PlanEngine(db, broker, now=lambda: NOW)
    application.include_router(options.router)
    application.dependency_overrides[require_ibkr_auth] = lambda: OptionData()
    return application


if __name__ == "__main__":
    import uvicorn
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    print(json.dumps({"port": sock.getsockname()[1]}), flush=True)
    uvicorn.run(app(sys.argv[1]), log_level="error", access_log=False, loop="asyncio", fd=sock.fileno())
