import base64
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import hmac
import json

from models.option_management import OptionExitObservation
from services.market_data_quality import quote_quality

MANAGED_OPTION_REF = ":option-exit-"
TERMINAL_OPTION_EXIT = {"filled", "canceled", "not_sent"}
_WORKING = {"submitted", "presubmitted"}
_PENDING = {"pendingcancel", "pendingsubmit", "apipending"}
_CANCELED = {"cancelled", "apicancelled", "canceled", "apicanceled"}


def option_exit_ref(plan_id: str, revision: int, idempotency_key: str) -> str:
    digest = sha256(idempotency_key.encode()).hexdigest()[:24]
    return f"ORBIT:P2:{plan_id}:{revision}{MANAGED_OPTION_REF}{digest}"


def is_managed_option_ref(order_ref) -> bool:
    return isinstance(order_ref, str) and order_ref.startswith("ORBIT:P2:") and MANAGED_OPTION_REF in order_ref


def sign_option_exit(payload: dict, secret: bytes) -> str:
    encoded = base64.urlsafe_b64encode(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).decode()
    signature = hmac.new(secret, encoded.encode(), sha256).hexdigest()
    return f"{encoded}.{signature}"


def read_option_exit_token(token: str, secret: bytes, now: datetime) -> dict | None:
    try:
        encoded, signature = token.split(".", 1)
        expected = hmac.new(secret, encoded.encode(), sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            return None
        value = json.loads(base64.urlsafe_b64decode(encoded))
        expiry = datetime.fromisoformat(value["expires_at"])
        return value if expiry > now else None
    except (KeyError, ValueError, TypeError):
        return None


def option_exit_market(long_quote, short_quote=None) -> tuple[Decimal, Decimal]:
    long_bid, long_ask = Decimal(str(long_quote.bid)), Decimal(str(long_quote.ask))
    if short_quote is None:
        return long_bid, long_ask
    return long_bid - Decimal(str(short_quote.ask)), long_ask - Decimal(str(short_quote.bid))


def verified_option_exit_market(quotes, now) -> tuple[Decimal, Decimal]:
    if not quotes or any(q.market_data_type != "live" or not quote_quality(
        q.received_at, q.market_data_type, q.bid, q.ask, now=now,
    )["entry_data_eligible"] for q in quotes):
        raise ValueError("A fresh live two-sided quote is required for every option leg.")
    bid, ask = option_exit_market(*quotes)
    if ask <= 0 or not bid <= ask:
        raise ValueError("A positive limit credit cannot be checked against this market.")
    return bid, ask


def reconcile_option_exit(record: dict, observation: OptionExitObservation | None,
                          executed: Decimal | None, position_verified: bool) -> dict:
    status = observation.status.casefold() if observation else ""
    order_id = observation.order_id if observation and observation.order_id > 0 else record.get("order_id")
    qty = record["quantity"]
    consistent = executed is not None and position_verified and 0 <= executed <= qty
    result = {"order_id": order_id, "filled_quantity": int(executed) if consistent else None, "can_cancel": False}
    if consistent and executed == qty and (not observation or status == "filled"):
        return {**result, "status": "filled", "reason": None}
    if consistent and status in _CANCELED and observation.filled == executed:
        return {**result, "status": "canceled", "reason": None}
    if consistent and executed == qty:
        return {**result, "status": "uncertain", "reason": "The full execution is recorded. Waiting for the broker's terminal status."}
    if not consistent or (observation and observation.filled is not None and observation.filled != executed):
        return {**result, "status": "uncertain", "reason": "Check positions. Broker order and signed execution evidence do not agree."}
    if status in _WORKING or status in _PENDING:
        if record.get("cancel_requested") or status == "pendingcancel":
            return {**result, "status": "cancel_pending", "reason": "Waiting for the broker to confirm cancellation."}
        if status in _PENDING:
            return {**result, "status": "reserved", "reason": "Waiting for broker acknowledgement."}
        return {**result, "status": "partially_filled" if executed else "working",
                "can_cancel": bool(order_id), "reason": None}
    return {**result, "status": "uncertain", "reason": "Broker order status is unconfirmed. Check IBKR before taking action."}
