"""Read-only Level 0/1/2 memory projection of the durable engine store."""
from collections import Counter
from datetime import datetime, timezone

from domain.agent_behavioral_memory import build_behavioral_memory
from domain.review_analytics import build_review_analytics
from domain.trade_results import playbook_stats, project_trades
from services.plan_values import ET


async def memory_preview(db, level: int):
    if level == 0:
        return None
    records = await db.review_records()
    trades, _ = project_trades(records, datetime.now(timezone.utc))
    return playbook_stats(trades)


async def behavioral_memory_preview(db, level: int):
    if level < 2:
        return None
    now = datetime.now(timezone.utc)
    today_et = now.astimezone(ET).date().isoformat()
    records = await db.review_records()
    trades, _ = project_trades(records, now)
    return build_behavioral_memory(trades, today_et)


async def coaching_memory_summary(db, level: int) -> dict | None:
    """Aggregated, redacted Level 1/2 closed-trade coaching summary."""
    if level == 0:
        return None
    now = datetime.now(timezone.utc)
    records = await db.review_records()
    trades, _ = project_trades(records, now)
    summary = summarize_coaching_trades(trades)
    if level >= 2:
        today_et = now.astimezone(ET).date().isoformat()
        summary["behavioral"] = build_behavioral_memory(trades, today_et).model_dump()
    return summary


def summarize_coaching_trades(trades: list[dict]) -> dict:
    closed = [t for t in trades if t["status"] == "closed"]
    analytics = build_review_analytics(closed)
    tag_counts = Counter(
        tag
        for t in closed
        for tag in (t.get("journal") or {}).get("tags", [])
    )
    return {
        "playbooks": [stat.model_dump() for stat in playbook_stats(closed)],
        "summary": analytics["summary"],
        "discipline": analytics["discipline"],
        "tag_counts": dict(sorted(tag_counts.items())),
    }
