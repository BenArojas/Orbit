"""In-memory reconciled ledger cache synced to DatabaseService._write_seq."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from services.plan_ledger import reconcile_ledger

_ET = ZoneInfo("America/New_York")


class PlanLedgerCache:
    """Avoids full SQLite execution/commission scans without overwriting concurrent fills."""

    def __init__(self) -> None:
        self._cached: dict | None = None
        self._cached_day: str | None = None
        self._cached_seq: int | None = None
        self._generation = 0
        self._dirty = True

    def invalidate(self) -> None:
        self._generation += 1
        self._dirty = True
        self._cached = None

    def _is_valid(self, now: datetime, write_seq: int | None) -> bool:
        if self._dirty or self._cached is None:
            return False
        if write_seq is None or self._cached_seq != write_seq:
            return False
        today = now.astimezone(_ET).date().isoformat()
        if self._cached_day != today:
            return False
        cooldown = self._cached.get("cooldown_until")
        if cooldown and datetime.fromisoformat(cooldown) <= now:
            return False
        return True

    async def get_or_reconcile(self, engine) -> dict:
        now = engine.now()
        seq_before = getattr(engine.db, "_write_seq", None)
        if self._is_valid(now, seq_before):
            return self._cached  # type: ignore[return-value]
        gen_before = self._generation
        result = await reconcile_ledger(engine)
        seq_after = getattr(engine.db, "_write_seq", None)
        # reconcile_ledger itself performs at most 1 write (record_engine_reconciliation).
        # If any concurrent fill/write occurred mid-flight, do not publish this snapshot.
        no_concurrent_write = (
            seq_before is not None
            and seq_after is not None
            and seq_after <= seq_before + 1
            and self._generation == gen_before
        )
        if no_concurrent_write:
            self._cached = result
            self._cached_day = now.astimezone(_ET).date().isoformat()
            self._cached_seq = seq_after
            self._dirty = False
        return result
