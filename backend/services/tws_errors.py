"""Broker guard and rejection errors."""
import json

from exceptions import IBKRConnectionError
from models.tws_execution_assistant import TwsAdvancedReject


class TwsPlaceOrderGuardError(Exception):
    """Raised before placeOrder() when a pre-submit guard fails deterministically.

    The order was never sent to TWS — the outcome is not ambiguous.
    error_code matches Orbit's typed error vocabulary for the router to map.
    """

    def __init__(self, error_code: str) -> None:
        super().__init__(error_code)
        self.error_code = error_code


class TwsAdvancedRejectError(Exception):
    """Raised when TWS returns an overridable advanced reject during placeOrder."""

    def __init__(self, reject: TwsAdvancedReject) -> None:
        super().__init__(reject.reason)
        self.reject = reject


class EngineSubmissionInterruptedError(IBKRConnectionError):
    """Raised when a Phase 5 engine submission fails after at least one broker call."""

    def __init__(self, message: str, *, sent_refs: list[str]) -> None:
        super().__init__(message)
        self.sent_refs = sent_refs


def _advanced_reject_from_raw(order_id: int | None, raw: str) -> TwsAdvancedReject:
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        return TwsAdvancedReject(order_id=order_id, reason="TWS rejected the order.", override_codes=[], raw=raw)

    codes: list[str] = []
    if isinstance(parsed, dict):
        for key in ("8229", "errorCode", "code", "override", "overrideCode"):
            value = parsed.get(key)
            if isinstance(value, str) and value:
                codes.extend(part.strip() for part in value.split(",") if part.strip())
        reason = str(
            parsed.get("message") or parsed.get("errorMsg") or parsed.get("reason")
            or "TWS rejected the order."
        )
        return TwsAdvancedReject(
            order_id=order_id, reason=reason, override_codes=sorted(set(codes)), raw=parsed
        )
    return TwsAdvancedReject(order_id=order_id, reason="TWS rejected the order.", override_codes=[], raw=raw)
