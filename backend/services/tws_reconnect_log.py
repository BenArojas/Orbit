"""Persist only complete position snapshots for a verified paper account."""
from datetime import datetime, timezone
from hashlib import sha256
import sqlite3

from services.tws_errors import TwsPlaceOrderGuardError
from services.plan_values import number
from services.tws_account_scope import verify_trading_identity


async def record_reconnected_positions(adapter, positions, observed_at):
    try:
        account = verify_trading_identity(adapter)
    except TwsPlaceOrderGuardError:
        return
    baseline = {}
    for position in positions:
        contract = position.contract
        try:
            quantity = number(position.position)
        except ValueError:
            return
        if position.account != account or not contract.conId:
            return
        key = str(contract.conId)
        if key in baseline:
            return
        baseline[key] = {"quantity": str(quantity), "symbol": contract.symbol or None}
    try:
        await adapter._storage.record_broker_positions(
            sha256(account.encode()).hexdigest(), account, observed_at, baseline,
        )
    except sqlite3.Error as exc:
        adapter._storage_error = "Broker log persistence failed; reconciliation is required."
        raise RuntimeError("Broker position reconciliation could not be stored") from exc


def utc_timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")
