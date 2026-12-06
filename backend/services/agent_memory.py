"""Read-only Level 0/1 memory projection of the durable engine store."""
from collections import Counter
from datetime import datetime, timezone

from domain.review_analytics import build_review_analytics
from domain.trade_results import playbook_stats, project_trades


async def memory_preview(db, level):
    if level == 0:
        return None
    records = await db.review_records()
    trades, _ = project_trades(records, datetime.now(timezone.utc))
    return playbook_stats(trades)


async def coaching_memory_summary(db, level) -> dict | None:
    """Aggregated, redacted Level 1 closed-trade coaching summary."""
    if level == 0:
        return None
    records = await db.review_records()
    trades, _ = project_trades(records, datetime.now(timezone.utc))
    return summarize_coaching_trades(trades)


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
