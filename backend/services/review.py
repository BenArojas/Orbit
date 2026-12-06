"""Read and project the journal for the trusted desktop Review workspace."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Literal

from domain.review_analytics import build_review_analytics
from domain.review_export import export_ledger_csv, export_ledger_json
from domain.trade_replay import build_trade_replay
from domain.trade_results import classify_fills, playbook_stats, project_trades
from models.plan_engine import PlanDraft
from models.review import ReviewSnapshot, TradeJournal, TradeReplayResponse
from services.agent_privacy import load_settings


def connected_review_account(adapter) -> tuple[str | None, str | None, Literal["paper", "live", "disconnected"]]:
    """Return (account_id, account_hash, mode) for the active broker account."""
    if adapter is None or not adapter.is_connected():
        return None, None, "disconnected"
    get_account = getattr(adapter, "connected_account_id", None)
    get_mode = getattr(adapter, "account_mode", None)
    if not callable(get_account) or not callable(get_mode):
        return None, None, "disconnected"
    account_id = get_account()
    mode = get_mode()
    if not account_id or mode not in ("paper", "live"):
        return None, None, "disconnected"
    return account_id, hashlib.sha256(account_id.encode()).hexdigest(), mode


async def build_review(db, adapter=None) -> ReviewSnapshot:
    account_id, account_hash, mode = connected_review_account(adapter)
    if mode == "disconnected":
        return ReviewSnapshot(
            connected=False,
            account_mode="disconnected",
            trades=[],
            playbooks=[],
            memory=None,
            unmatched=[],
            last_reconciled_at=None,
            analytics=build_review_analytics([]),
        )
    records = await db.review_records(account_id=account_id, account_hash=account_hash)
    now = datetime.now(timezone.utc)
    trades, unmatched = project_trades(records, now, stories=True)
    stats = playbook_stats(trades)
    analytics = build_review_analytics(trades)
    settings = await load_settings(db)
    return ReviewSnapshot(
        connected=True,
        account_mode=mode,
        trades=trades,
        playbooks=stats,
        memory=stats if settings.memory_level else None,
        unmatched=unmatched,
        last_reconciled_at=records["last_reconciled_at"],
        analytics=analytics,
    )


async def save_trade_journal(db, plan_id: str, *, tags: list[str], notes: str, market_posture: str | None, adapter=None) -> TradeJournal | None:
    _, account_hash, _ = connected_review_account(adapter)
    if account_hash is None:
        return None
    saved = await db.upsert_trade_journal(
        plan_id, account_hash=account_hash, tags=tags, notes=notes.strip(), market_posture=market_posture,
    )
    return TradeJournal.model_validate(saved) if saved is not None else None


async def build_trade_replay_for_plan(db, plan_id: str, adapter=None) -> TradeReplayResponse | None:
    account_id, account_hash, mode = connected_review_account(adapter)
    if mode == "disconnected":
        return None
    records = await db.review_records(account_id=account_id, account_hash=account_hash)
    plan = next((p for p in records["plans"] if p["id"] == plan_id), None)
    if plan is None:
        return None
    now = datetime.now(timezone.utc)
    trades, _ = project_trades(records, now, stories=False)
    trade = next((t for t in trades if t["plan_id"] == plan_id), None)
    if trade is None:
        return None
    refs, matched, _ = classify_fills(records)
    revisions = {r["revision"]: r for r in records["revisions"] if r["id"] == plan_id}
    rev = revisions.get(trade["traded_revision"]) if trade["traded_revision"] is not None else None
    draft = PlanDraft.model_validate((rev or plan)["draft"])
    events = [e for e in records["events"] if e["plan_id"] == plan_id]
    ordered = sorted(matched.get(plan_id, []), key=lambda f: (f.get("executed_at") or "", f["execution_id"]))
    daily_bars = [] if draft.instrument == "option_spread" else (records.get("daily_bars") or {}).get(draft.conid, [])
    replay = build_trade_replay(
        plan_id, draft, trade.get("symbol"), ordered, refs, events, daily_bars,
        trade.get("opened_at"), trade.get("closed_at"),
    )
    return TradeReplayResponse.model_validate(replay)


async def export_review_ledger(db, fmt: str, adapter=None) -> tuple[str, str, str]:
    account_id, account_hash, mode = connected_review_account(adapter)
    if mode == "disconnected":
        trades = []
    else:
        records = await db.review_records(account_id=account_id, account_hash=account_hash)
        trades, _ = project_trades(records, datetime.now(timezone.utc), stories=False)
    analytics = build_review_analytics(trades)
    if fmt == "json":
        return export_ledger_json(trades, analytics), "application/json", "orbit-review-ledger.json"
    return export_ledger_csv(trades), "text/csv; charset=utf-8", "orbit-review-ledger.csv"
