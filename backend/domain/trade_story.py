"""Build chronological timelines without repeating mirrored execution events."""
import json
from datetime import datetime, timezone


def utc(value):
    if not value:
        return None
    try:
        time = datetime.fromisoformat(value)
        return time.astimezone(timezone.utc).isoformat(timespec="microseconds") if time.tzinfo else None
    except (TypeError, ValueError):
        return None


def item(id_, at, kind, label, detail=None):
    return {"id": id_, "at": utc(at), "kind": kind, "label": label, "detail": detail}


def trade_timeline(revisions, refs, events, fills):
    items = [
        item(f"revision:{rev}", row["created_at"], "revision", f"Plan revision {rev} accepted")
        for rev, row in revisions.items()
    ]
    for index, event in enumerate(events):
        if event["kind"] != "execution":
            items.append(event_item(index, event))
    submission_times = {
        row["payload"].get("revision"): row["payload"].get("submitted_at")
        for row in events if row["kind"] == "submission" and row["payload"].get("submitted_at")
    }
    for index, ref in enumerate(refs):
        leg = json.loads(ref["payload"])
        label = str(leg.get("role", "Order")).replace("_", " ").capitalize()
        items.append(item(f"order:{index}", submission_times.get(ref["revision"]), "order",
                          f"{label}: {'sent' if ref['submitted'] else 'registered'}"))
    items.extend(fill_item(fill) for fill in fills)
    return sorted(items, key=lambda row: (row["at"] is None, row["at"] or "", row["id"]))


def event_item(index, event):
    payload = event["payload"]
    kind = event["kind"]
    if kind == "submission":
        status = str(payload.get("status", "recorded")).replace("_", " ")
        return item(f"event:{index}", payload.get("submitted_at") or payload.get("updated_at")
                    or payload.get("created_at"), "submission", f"Order submission: {status}")
    return item(f"event:{index}", payload.get("at") or payload.get("created_at"),
                "management", kind.replace("_", " ").capitalize())


def fill_item(fill):
    label = {"BOT": "Buy fill", "SLD": "Sell fill"}.get(fill.get("side"), "Broker fill")
    detail = f"{fill['quantity']} at {fill['price']} {fill.get('currency', '')}".rstrip()
    fee = fill.get("commission")
    if fee and fee.get("amount") is not None:
        detail += f" · Commission {fee['amount']} {fee.get('currency') or ''}".rstrip()
    else:
        detail += " · Commission unavailable"
    return item(f"fill:{fill['execution_id']}", fill.get("executed_at"), "fill", label, detail)
