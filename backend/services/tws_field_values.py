"""Private IB field values and sentinel mapping."""
import logging
import math
import re
from typing import TYPE_CHECKING

from ib_async import Order

if TYPE_CHECKING:
    from models.execution_plan import ExecutionPlan


_IBKR_UNSET = 1.7976931348623157e+308
# IBKR paper IDs are "DU" plus digits, optionally with one letter after "DU"
# (observed on a real paper Gateway). Live accounts begin with "U".
PAPER_ACCOUNT_PATTERN = re.compile(r"DU[A-Z]?[0-9]+")
_MDT_MAP: dict[int, str] = {1: "live", 2: "frozen", 3: "delayed", 4: "delayed_frozen"}

# IBKR codes that are expected market-data permission responses, not real errors.
# 10089: no live subscription, delayed data may be available.
# 10090: partial subscription.
# 10197: no data during a competing live session (paper accounts borrow market
# data from their live user, so a login with either account anywhere triggers it).
_EXPECTED_MDT_ERRORS: frozenset[int] = frozenset({10089, 10090, 10197})

_ib_log = logging.getLogger("ib_async")


_EXPECTED_MDT_PATTERN = re.compile(
    r"\b(" + "|".join(str(c) for c in _EXPECTED_MDT_ERRORS) + r")\b"
)


class _SuppressExpectedMdtWarnings(logging.Filter):
    """Downgrades expected IBKR market-data permission log lines to DEBUG.

    Attached to the ib_async logger only during get_quote(); removed in finally
    so unrelated ib_async warnings are never silenced.
    Uses a word-boundary pattern so a conid like 100890 is not a false match.
    """
    def filter(self, record: logging.LogRecord) -> bool:
        if _EXPECTED_MDT_PATTERN.search(record.getMessage()):
            record.levelno = logging.DEBUG
            record.levelname = "DEBUG"
        return True


def _quote_val(val: object) -> float | None:
    """Map IBKR nan / unset sentinel / None to Python None."""
    if val is None:
        return None
    try:
        f = float(val)  # type: ignore[arg-type]
        return None if (not math.isfinite(f) or abs(f) >= _IBKR_UNSET) else f
    except (TypeError, ValueError):
        return None


def _lmt_price(val: float) -> float | None:
    return val if val and 0 < val < _IBKR_UNSET else None


def _nan_to_none(v: float) -> float | None:
    """ib_async reports unset portfolio/PnL floats as nan — or as IB's
    DBL_MAX sentinel, same as the quote fields _quote_val guards."""
    return None if v is None or math.isnan(v) or abs(v) >= _IBKR_UNSET else v


def _order_stop_price(order: Order) -> float | None:
    return _lmt_price(getattr(order, "auxPrice", None))


def _order_parent_id(order: Order) -> int | None:
    return order.parentId or None


def _order_oca_group(order: Order) -> str | None:
    return order.ocaGroup or None


def _order_ref(order: Order) -> str | None:
    return order.orderRef or None


def _apply_plan_prices(order: Order, plan: "ExecutionPlan") -> None:
    if plan.order_type in ("LMT", "STP LMT") and plan.limit_price is not None:
        order.lmtPrice = plan.limit_price
    if plan.order_type in ("STP", "STP LMT") and plan.stop_price is not None:
        order.auxPrice = plan.stop_price
