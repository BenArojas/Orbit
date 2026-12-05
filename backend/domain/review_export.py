"""Pure redacted CSV / JSON serializer for the audited Review trade ledger."""
from __future__ import annotations

import csv
import io
import json

LEDGER_COLUMNS = (
    "plan_id", "symbol", "instrument", "direction", "playbook", "status",
    "opened_at", "closed_at", "planned_entry", "avg_entry",
    "slippage_cents", "slippage_r", "mae_usd", "mae_r", "mfe_usd", "mfe_r",
    "planned_risk_usd", "net_realized_usd", "realized_r",
    "discipline", "market_posture", "time_of_day", "tags", "notes",
)


def _ledger_row(trade: dict) -> dict:
    eq = trade.get("execution_quality") or {}
    exc = trade.get("excursion") or {}
    journal = trade.get("journal") or {}
    return {
        "plan_id": trade["plan_id"],
        "symbol": trade.get("symbol") or "",
        "instrument": trade["instrument"],
        "direction": trade.get("direction", "long"),
        "playbook": trade["playbook"],
        "status": trade["status"],
        "opened_at": trade.get("opened_at") or "",
        "closed_at": trade.get("closed_at") or "",
        "planned_entry": eq.get("planned_entry") or "",
        "avg_entry": eq.get("avg_entry") or "",
        "slippage_cents": eq.get("slippage_cents") or "",
        "slippage_r": eq.get("slippage_r") or "",
        "mae_usd": exc.get("mae_usd") or "",
        "mae_r": exc.get("mae_r") or "",
        "mfe_usd": exc.get("mfe_usd") or "",
        "mfe_r": exc.get("mfe_r") or "",
        "planned_risk_usd": trade.get("planned_risk_usd") or "",
        "net_realized_usd": trade.get("net_realized_usd") or "",
        "realized_r": trade.get("realized_r") or "",
        "discipline": trade.get("discipline", "open"),
        "market_posture": journal.get("market_posture") or "",
        "time_of_day": trade.get("time_of_day", "unknown"),
        "tags": ";".join(journal.get("tags") or []),
        "notes": journal.get("notes") or "",
    }


def export_ledger_csv(trades: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=LEDGER_COLUMNS)
    writer.writeheader()
    for trade in trades:
        writer.writerow(_ledger_row(trade))
    return buf.getvalue()


def export_ledger_json(trades: list[dict], analytics: dict) -> str:
    payload = {
        "summary": analytics["summary"],
        "trades": [_ledger_row(trade) for trade in trades],
    }
    return json.dumps(payload, indent=2)
