"""Read-only Level 0/1 memory projection of the durable engine store."""
from datetime import datetime, timezone

from domain.trade_results import playbook_stats, project_trades


async def memory_preview(db, level):
    if level == 0:
        return None
    records = await db.review_records()
    trades, _ = project_trades(records, datetime.now(timezone.utc))
    return playbook_stats(trades)
