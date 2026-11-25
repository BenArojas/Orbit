"""Read and project the journal for the trusted desktop Review workspace."""
from datetime import datetime, timezone

from domain.trade_results import playbook_stats, project_trades
from models.review import ReviewSnapshot
from services.agent_privacy import load_settings


async def build_review(db) -> ReviewSnapshot:
    records = await db.review_records()
    now = datetime.now(timezone.utc)
    trades, unmatched = project_trades(records, now, stories=True)
    stats = playbook_stats(trades)
    settings = await load_settings(db)
    return ReviewSnapshot(
        trades=trades, playbooks=stats, memory=stats if settings.memory_level else None,
        unmatched=unmatched, last_reconciled_at=records["last_reconciled_at"],
    )
