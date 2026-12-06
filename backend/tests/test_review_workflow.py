from decimal import Decimal

from fastapi.testclient import TestClient

from tests.review_fixture import SECRET, app

HEADERS = {"X-Orbit-Session": SECRET}


def read(client):
    response = client.get("/engine/review", headers=HEADERS)
    assert response.status_code == 200, response.text
    return response.json()


def assert_results(snapshot):
    rows = {row["conid"]: row for row in snapshot["trades"]}
    assert Decimal(rows[1]["net_realized_usd"]) == Decimal("2")
    assert Decimal(rows[1]["planned_risk_usd"]) == Decimal("2")
    assert Decimal(rows[1]["realized_r"]) == 1
    assert Decimal(rows[2]["net_realized_usd"]) == Decimal("-52")
    assert Decimal(rows[2]["planned_risk_usd"]) == 200
    assert snapshot["playbooks"] == [{"playbook": "bo", "trades": 2, "wins": 1, "win_rate": "0.5000", "average_r": "0.3700"}]
    assert snapshot["memory"] == snapshot["playbooks"]
    assert [row["kind"] for row in rows[1]["timeline"]].count("fill") == 2
    assert {item["kind"] for item in snapshot["unmatched"]} == {"execution", "position_change"}
    assert len(snapshot["unmatched"]) == 2
    assert all("plan_id" not in item and "account" not in item for item in snapshot["unmatched"])


def test_review_retains_verified_results_and_unmatched_after_reconnect(tmp_path):
    path = str(tmp_path / "review.db")
    with TestClient(app(path)) as client:
        assert client.get("/engine/review").status_code == 401
        disconnected = read(client)
        assert disconnected["connected"] is False and disconnected["trades"] == [] and disconnected["unmatched"] == []
        assert client.post("/fixture/review/baseline", headers=HEADERS).is_success
        assert client.post("/fixture/review/pending", headers=HEADERS).is_success
        pending = read(client)
        assert pending["connected"] is True and pending["account_mode"] == "paper"
        assert next(row for row in pending["trades"] if row["conid"] == 1)["net_realized_usd"] is None
        assert pending["playbooks"][0]["trades"] == 1
        assert client.post("/fixture/review/replay", headers=HEADERS).is_success
        snapshot = read(client)
        assert_results(snapshot)
        assert snapshot == read(client)
        # Switching to a Live account isolates Review strictly to that account (0 paper trades/fills shown).
        assert client.post("/fixture/account/U999999/4001", headers=HEADERS).is_success
        live_snap = read(client)
        assert live_snap["connected"] is True and live_snap["account_mode"] == "live"
        assert live_snap["trades"] == [] and live_snap["playbooks"] == [] and live_snap["unmatched"] == []
        paper_plan_id = snapshot["trades"][0]["plan_id"]
        journal = client.put(
            f"/engine/review/trades/{paper_plan_id}/journal", headers=HEADERS,
            json={"tags": ["chased"], "notes": "wrong account", "market_posture": None},
        )
        assert journal.status_code == 404
    with TestClient(app(path)) as client:
        # After process restart, Review stays hidden until an account connects.
        after_restart = read(client)
        assert after_restart["connected"] is False and after_restart["trades"] == [] and after_restart["unmatched"] == []
        assert client.post("/fixture/review/replay", headers=HEADERS).is_success
        reconnected = read(client)
        assert {**reconnected, "last_reconciled_at": snapshot["last_reconciled_at"]} == snapshot
        assert_results(read(client))
        assert client.post("/fixture/memory/0", headers=HEADERS).is_success
        assert read(client)["memory"] is None
