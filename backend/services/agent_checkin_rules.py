from datetime import datetime, timedelta
from decimal import Decimal

from models.agent_runtime import CheckIn
from services.agent_thesis_context import bar_time
from services.live_order_roles import is_target_role

LIFETIME = timedelta(seconds=45)
CLOCK_SKEW = timedelta(seconds=5)


def evaluate_checkin(kind, event_id, trade, occurred, now):
    if not occurred - CLOCK_SKEW <= now < occurred + LIFETIME:
        return None
    choices = ["keep_plan"]
    if trade.get("can_stop_to_entry") and kind != "near_stop":
        choices.append("stop_to_entry")
    if trade.get("can_exit"):
        choices.append("exit_now")
    if len(choices) < 3 and (trade.get("partial_fill") or {}).get("can_cancel_remainder"):
        choices.append("cancel_remainder")
    return CheckIn(id=event_id, plan_id=trade["plan_id"], symbol=trade["symbol"], kind=kind, choices=choices,
                   use_live_fork=kind == "target" and bool(trade.get("target1_fork")),
                   occurred_at=occurred.isoformat(), expires_at=(occurred + LIFETIME).isoformat())


def execution_signals(events, roles):
    for event in events:
        if event["kind"] != "execution":
            continue
        payload = event["payload"]
        role = roles.get(payload.get("order_ref"), "")
        if payload.get("side") == "BOT" or is_target_role(role):
            yield ("target" if is_target_role(role) else "fill",
                   event["event_id"], datetime.fromisoformat(payload["executed_at"]))


def is_near_stop(trade, quote):
    stop = trade.get("current_stop")
    if not stop or not quote["entry_data_eligible"] or quote["market_data_type"] != "live":
        return False
    stop, bid = Decimal(stop), Decimal(str(quote["bid"]))
    return Decimal(0) <= bid - stop <= stop * Decimal("0.005")


def volume_signal(rows, now, bounds):
    if not bounds or not bounds[0] <= now < bounds[1]:
        return None
    interval = timedelta(minutes=5)
    completed = [r for r in rows if bounds[0] <= bar_time(r) <= now - interval and (r.get("v") or 0) > 0]
    if len(completed) < 6:
        return None
    candle, baseline = completed[-1], completed[-6:-1]
    completed_at = bar_time(candle) + interval
    if now - completed_at >= LIFETIME or candle["v"] * 5 < 2 * sum(r["v"] for r in baseline):
        return None
    return completed_at
