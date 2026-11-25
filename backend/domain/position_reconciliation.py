"""Identify observed position movements not explained by broker fills."""
from collections import defaultdict
from decimal import Decimal

from domain.trade_story import utc
from services.plan_values import number


def unexplained_positions(previous, current, fills, seen, start, end):
    explained = defaultdict(Decimal)
    for fill in fills:
        if fill["execution_id"] in seen or not (start < (utc(fill.get("executed_at")) or "") <= end):
            continue
        if fill.get("side") in {"BOT", "SLD"}:
            try:
                quantity = number(fill.get("quantity"))
            except ValueError:
                continue
            if quantity > 0:
                sign = 1 if fill["side"] == "BOT" else -1
                explained[str(fill["conid"])] += sign * quantity
    for conid in sorted(previous.keys() | current.keys()):
        old, new = previous.get(conid), current.get(conid)
        before = Decimal(old["quantity"]) if old else Decimal(0)
        after = Decimal(new["quantity"]) if new else Decimal(0)
        delta = after - before - explained[conid]
        if delta:
            yield {"kind": "position_change", "conid": int(conid), "symbol": (new or old)["symbol"],
                   "observed_from": start, "observed_to": end, "before": str(before),
                   "after": str(after), "unexplained_delta": str(delta)}
