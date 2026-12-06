"""Focused Track 5 tests: slippage, MAE/MFE, short close, spreads, discipline, replay, journal, export."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from domain.review_analytics import classify_discipline, compute_execution_quality
from models.plan_engine import PlanDraft
from routers.review import router as review_router
from services.db import DatabaseService
from sidecar_security import SESSION_HEADER, SidecarSecurityMiddleware

SECRET = "track5-review-secret"
HEADERS = {SESSION_HEADER: SECRET}
ACCT = "DU12345"
ACCT_HASH = hashlib.sha256(ACCT.encode()).hexdigest()


async def _record_fill(db: DatabaseService, exec_id: str, ref: str, conid: int, symbol: str, side: str, qty: int, price: str, at: str):
    await db.record_broker_execution(exec_id, {
        "execution_id": exec_id, "order_ref": ref, "conid": conid,
        "symbol": symbol, "account": ACCT, "side": side, "quantity": qty,
        "price": price, "currency": "USD", "executed_at": at,
    })
    await db.record_broker_commission(exec_id, {"execution_id": exec_id, "amount": "1.00", "currency": "USD"})


async def _seed_trade(db: DatabaseService, spec: dict):
    pid, conid, direction = spec["plan_id"], spec["conid"], spec.get("direction", "long")
    draft = {
        "conid": conid, "instrument": "stock", "direction": direction,
        "entry": spec["entry"], "stop": spec["stop"], "targets": [spec["target"]],
        "risk_budget": "100", "horizon": "swing", "playbook": spec.get("playbook", "bo"),
    }
    await db.save_engine_plan(draft, plan_id=pid, now=datetime.fromisoformat(spec["opened_at"]))
    e_act, x_act = ("SELL", "BUY") if direction == "short" else ("BUY", "SELL")
    e_side, x_side = ("SLD", "BOT") if direction == "short" else ("BOT", "SLD")
    e_ref = f"ORBIT:P2:{pid}:1:entry"
    x_ref = f"ORBIT:P2:{pid}:1:{'exit' if spec.get('early_exit') else 'target_1'}"
    await db.register_engine_orders(pid, 1, [
        {"order_ref": e_ref, "role": "entry", "conid": conid, "action": e_act, "quantity": spec["qty"]},
        {"order_ref": x_ref, "role": "exit" if spec.get("early_exit") else "target_1", "conid": conid, "action": x_act, "quantity": spec["qty"]},
    ], ACCT_HASH)
    if spec.get("widened"):
        await db.record_engine_event(f"widen:{pid}", pid, "stop_widened", {"old_stop": spec["stop"], "new_stop": "48.00", "reason": "room", "at": spec["opened_at"]})
    if spec.get("early_exit"):
        await db.record_engine_event(f"exit:{pid}", pid, "trade_exited", {"quantity": str(spec["qty"]), "at": spec["closed_at"]})
    await _record_fill(db, f"{pid}:e1", e_ref, conid, spec["symbol"], e_side, spec["qty"], spec["fill_entry"], spec["opened_at"])
    await _record_fill(db, f"{pid}:x1", x_ref, conid, spec["symbol"], x_side, spec["qty"], spec["fill_exit"], spec["closed_at"])


@pytest.fixture
async def review_app(tmp_path):
    db = DatabaseService(str(tmp_path / "track5.db"))
    await db.initialize()
    await _seed_trade(db, {
        "plan_id": "plan-win", "conid": 101, "symbol": "NVDA", "entry": "100.00", "stop": "98.00", "target": "106.00",
        "fill_entry": "100.05", "fill_exit": "106.05", "qty": 50,
        "opened_at": "2026-11-10T14:45:00+00:00", "closed_at": "2026-11-11T19:00:00+00:00",
    })
    await _seed_trade(db, {
        "plan_id": "plan-widen", "conid": 102, "symbol": "AMD", "entry": "50.00", "stop": "49.00", "target": "53.00",
        "fill_entry": "50.00", "fill_exit": "48.00", "qty": 100, "widened": True,
        "opened_at": "2026-11-12T17:00:00+00:00", "closed_at": "2026-11-12T19:30:00+00:00",
    })
    await _seed_trade(db, {
        "plan_id": "plan-short", "conid": 103, "symbol": "TSLA", "direction": "short",
        "entry": "200.00", "stop": "202.00", "target": "194.00",
        "fill_entry": "200.00", "fill_exit": "194.00", "qty": 10,
        "opened_at": "2026-11-13T15:00:00+00:00", "closed_at": "2026-11-14T15:30:00+00:00",
    })
    t1 = int(datetime(2026, 11, 10, 14, 30, tzinfo=timezone.utc).timestamp() * 1000)
    t2 = int(datetime(2026, 11, 11, 14, 30, tzinfo=timezone.utc).timestamp() * 1000)
    await db.upsert_daily_bars(101, [
        {"t": t1, "o": 100.0, "h": 104.0, "l": 99.05, "c": 103.5, "v": 1_000_000},
        {"t": t2, "o": 103.5, "h": 108.05, "l": 102.0, "c": 106.0, "v": 1_200_000},
    ])
    app = FastAPI()
    app.add_middleware(SidecarSecurityMiddleware, secret=SECRET)
    app.include_router(review_router)
    app.state.db = db
    app.state.tws_adapter = SimpleNamespace(
        is_connected=lambda: True, connected_account_id=lambda: ACCT, account_mode=lambda: "paper",
    )
    yield app
    await db.close()


def test_review_slippage_excursion_short_close_and_summary(review_app):
    client = TestClient(review_app)
    snap = client.get("/engine/review", headers=HEADERS).json()
    by_id = {t["plan_id"]: t for t in snap["trades"]}
    win = by_id["plan-win"]
    assert win["execution_quality"]["slippage_cents"] == "5.00"
    assert Decimal(win["execution_quality"]["slippage_r"]) == Decimal("0.0250")
    assert win["excursion"]["source"] == "cached_daily_bars"
    assert Decimal(win["excursion"]["mae_usd"]) == Decimal("-50.00")
    assert Decimal(win["excursion"]["mfe_usd"]) == Decimal("400.00")
    assert win["discipline"] == "followed_plan" and win["time_of_day"] == "open_drive"
    # Overnight short records cover timestamp (Nov 14), not entry timestamp (Nov 13)
    assert by_id["plan-short"]["closed_at"].startswith("2026-11-14")
    summary = snap["analytics"]["summary"]
    assert summary["closed_trades"] == 3
    assert summary["net_realized_usd"] == "154.00"
    assert summary["max_drawdown_usd"] == "202.00"


def test_review_journal_replay_and_export(review_app):
    client = TestClient(review_app)
    saved = client.put(
        "/engine/review/trades/plan-win/journal", headers=HEADERS,
        json={"tags": ["A+ setup"], "notes": "Clean opening drive breakout.", "market_posture": "healthy"},
    )
    assert saved.status_code == 200 and saved.json()["tags"] == ["A+ setup"]
    snap2 = client.get("/engine/review", headers=HEADERS).json()
    assert {"healthy", "unrecorded"} == {s["key"] for s in snap2["analytics"]["by_posture"]}
    replay = client.get("/engine/review/trades/plan-win/replay", headers=HEADERS).json()
    assert replay["bars_available"] is True and len(replay["candles"]) == 2
    assert {m["kind"] for m in replay["markers"]} == {"entry", "target"}
    csv_res = client.get("/engine/review/export?format=csv", headers=HEADERS)
    assert csv_res.status_code == 200 and "plan-win" in csv_res.text and ACCT not in csv_res.text
    json_res = client.get("/engine/review/export?format=json", headers=HEADERS)
    assert json.loads(json_res.text)["summary"]["closed_trades"] == 3 and ACCT not in json_res.text


@pytest.mark.parametrize("adapter", [None, SimpleNamespace(is_connected=lambda: True)])
def test_review_with_unverified_identity_hides_existing_history(review_app, adapter):
    review_app.state.tws_adapter = adapter
    with TestClient(review_app) as client:
        snapshot = client.get("/engine/review", headers=HEADERS).json()
        assert not snapshot["connected"] and not snapshot["trades"]
        assert client.get("/engine/review/trades/plan-win/replay", headers=HEADERS).status_code == 404
        export = client.get("/engine/review/export?format=json", headers=HEADERS).json()
        assert export["summary"]["closed_trades"] == 0
        saved = client.put("/engine/review/trades/plan-win/journal", headers=HEADERS, json={"notes": "blocked"})
        assert saved.status_code == 404


def test_spread_leg_slippage_and_partial_target_early_exit():
    draft = PlanDraft.model_validate({
        "conid": 501, "instrument": "option_spread", "entry": "4.00", "risk_budget": "400",
        "spread": {"spread_type": "bull_call", "long_conid": 501, "short_conid": 502,
                   "long_strike": "100", "short_strike": "110", "expiry": "20261218", "right": "C",
                   "underlying_conid": 101, "underlying_symbol": "NVDA"},
    })
    fills = [
        {"conid": 501, "side": "BOT", "quantity": "1", "price": "7.00", "executed_at": "2026-11-10T15:00:00+00:00", "order_ref": "r1"},
        {"conid": 502, "side": "SLD", "quantity": "1", "price": "3.00", "executed_at": "2026-11-10T15:00:00+00:00", "order_ref": "r1"},
    ]
    eq, *_ = compute_execution_quality(draft, fills, Decimal("400"))
    assert eq["slippage_cents"] == "0.00"

    refs = {
        "t1": {"payload": json.dumps({"role": "target_1"})},
        "ex": {"payload": json.dumps({"role": "exit"})},
    }
    ordered = [
        {"side": "BOT", "order_ref": "e1", "quantity": "10", "price": "100"},
        {"side": "SLD", "order_ref": "t1", "quantity": "5", "price": "103"},
        {"side": "SLD", "order_ref": "ex", "quantity": "5", "price": "101"},
    ]
    assert classify_discipline("closed", [{"kind": "trade_exited", "payload": {}}], ordered, refs, "long") == "early_exit"
