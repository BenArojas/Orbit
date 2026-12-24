"""Bounded in-memory comparison evidence registry with dual-clock expiry and race sequencing."""
from __future__ import annotations

import hashlib
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from domain.agent_setup_review import project_setup_playbooks
from domain.comparison_records import (
    PLAYBOOK_RULES,
    VALID_POSTURES,
    canonical_digest,
    compute_row_content_digest,
    extract_verified_playbooks,
    finite_float,
    normalize_filter_scope,
    parse_iso_date,
    parse_utc,
)
from models.agent_comparison import (
    BoardScopeRecord,
    ComparisonSelection,
    FilterScopeSnapshot,
    Posture,
    RegistryScopeGuard,
    ResolvedEvidence,
    RowEvidenceRecord,
    SectorObservationRecord,
    SectorStripRecord,
    SetupEvidenceSelection,
    SourceMembership,
)
from models.discovery import Evidence, EvidenceBatch
from models.market_scanner import BoardSnapshot, ScannerHygieneFilters

_ET_ZONE = ZoneInfo("America/New_York")
_ACCOUNT_SALT = secrets.token_bytes(32)

MAX_ROW_VERSIONS = 512
MAX_SECTOR_VERSIONS = 8
MAX_BOARD_SCOPES = 32
MAX_SEQ_TRACKING = 512
MAX_ABSENCE_TRACKING = 512
SECTOR_TTL_SEC = 120.0
BOARD_TTL_SEC = 40.0

__all__ = [
    "BOARD_TTL_SEC",
    "ComparisonRegistry",
    "RowBatchProvenance",
    "RowProvenance",
    "SECTOR_TTL_SEC",
    "Ticket",
    "extract_scope_guard",
    "extract_verified_playbooks",
    "normalize_filter_scope",
]


@dataclass(frozen=True)
class Ticket:
    """Publication ticket captured before an async operation."""

    valid: bool
    generation: int
    sequence: int
    issued_mono: float
    scope: RegistryScopeGuard | None = None


@dataclass(frozen=True)
class RowProvenance:
    """Exact per-row evaluation provenance captured during DiscoveryEvidenceService.evaluate."""

    sources: SourceMembership
    filter_scope: FilterScopeSnapshot | None = None
    orb_spread_valid_until_utc: datetime | None = None
    orb_spread_valid_until_mono: float | None = None


@dataclass(frozen=True)
class RowBatchProvenance:
    """Batch-level evaluation provenance passed to ComparisonRegistry.record_rows."""

    assessment_session: str | None
    rows_by_conid: dict[int, RowProvenance] = field(default_factory=dict)


def extract_scope_guard(adapter: Any) -> RegistryScopeGuard | None:
    """Derive in-memory connection + hashed local account scope without retaining raw account IDs."""
    if adapter is None or not callable(getattr(adapter, "is_connected", None)) or not adapter.is_connected():
        return None
    cid = getattr(adapter, "_connection_id", None)
    if not isinstance(cid, str) or not cid.strip():
        return None
    try:
        account = _local_single_account(adapter)
    except Exception:
        return None
    if not account:
        return None
    digest = hashlib.sha256(_ACCOUNT_SALT + account.encode("utf-8")).hexdigest()
    return RegistryScopeGuard(connection_id=cid, account_guard_hash=digest)


def _local_single_account(adapter: Any) -> str | None:
    getter = getattr(adapter, "connected_account_id", None)
    if callable(getter):
        val = getter()
        return val.strip() if isinstance(val, str) and val.strip() else None
    ib = getattr(adapter, "_ib", None)
    managed = getattr(ib, "managedAccounts", None)
    if callable(managed):
        accounts = managed()
        if isinstance(accounts, (list, tuple)) and len(accounts) == 1:
            first = accounts[0]
            return first.strip() if isinstance(first, str) and first.strip() else None
    return None


class ComparisonRegistry:
    """Bounded, synchronous, generation-scoped registry of verified discovery records."""

    def __init__(
        self,
        *,
        now_utc: Callable[[], datetime] | None = None,
        mono: Callable[[], float] = time.monotonic,
    ) -> None:
        self._now_utc = now_utc or (lambda: datetime.now(timezone.utc))
        self._mono = mono
        self._generation = 0
        self._seq = 0
        self._min_valid_seq = 0
        self._active_scope: RegistryScopeGuard | None = None
        self._rows: OrderedDict[str, RowEvidenceRecord] = OrderedDict()
        self._active_row_ref: dict[int, str] = {}
        self._row_latest_seq: OrderedDict[int, int] = OrderedDict()
        self._sectors: OrderedDict[str, SectorStripRecord] = OrderedDict()
        self._active_sector_ref: str | None = None
        self._sector_latest_seq = 0
        self._boards: OrderedDict[tuple[str, FilterScopeSnapshot], BoardScopeRecord] = OrderedDict()
        self._boards_by_id: dict[str, BoardScopeRecord] = {}
        self._board_latest_seq: OrderedDict[tuple[str, FilterScopeSnapshot], int] = OrderedDict()
        self._board_absence_seq: OrderedDict[tuple[str, FilterScopeSnapshot, int], int] = OrderedDict()

    @property
    def generation(self) -> int:
        return self._generation

    def reset(self) -> None:
        """Clear all retained records and advance generation so prior tickets fail closed."""
        self._generation += 1
        self._seq = 0
        self._min_valid_seq = 0
        self._active_scope = None
        self._rows.clear()
        self._active_row_ref.clear()
        self._row_latest_seq.clear()
        self._sectors.clear()
        self._active_sector_ref = None
        self._sector_latest_seq = 0
        self._boards.clear()
        self._boards_by_id.clear()
        self._board_latest_seq.clear()
        self._board_absence_seq.clear()

    def observe_scope(self, scope: RegistryScopeGuard | None) -> None:
        if self._active_scope is not None and self._active_scope != scope:
            self.reset()

    def accepts(self, ticket: Ticket, scope: RegistryScopeGuard | None) -> bool:
        if ticket.generation != self._generation:
            return False
        self.observe_scope(scope)
        return self._ticket_is_current(ticket)

    def reject(self, ticket: Ticket) -> None:
        if self._ticket_is_current(ticket):
            self.reset()

    def begin(self, scope: RegistryScopeGuard | None) -> Ticket:
        """Capture a monotonic publication ticket bound to the active connection and account."""
        self.observe_scope(scope)
        if scope is None:
            return Ticket(valid=False, generation=self._generation, sequence=0, issued_mono=self._mono())
        self._active_scope = scope
        self._seq += 1
        return Ticket(valid=True, generation=self._generation, sequence=self._seq, issued_mono=self._mono(), scope=scope)

    def _ticket_is_current(self, ticket: Ticket) -> bool:
        return (
            ticket.valid and ticket.scope is not None
            and ticket.generation == self._generation
            and ticket.sequence > self._min_valid_seq
            and self._active_scope == ticket.scope
        )

    def record_board(self, ticket: Ticket, board: BoardSnapshot, filters: ScannerHygieneFilters) -> None:
        """Record the latest served fresh/partial board for a preset and normalized filter scope."""
        if not self._ticket_is_current(ticket) or board.state not in ("fresh", "partial") or not board.snapshot_id:
            return
        assert ticket.scope is not None
        if board.connection_id != ticket.scope.connection_id:
            return
        fscope = normalize_filter_scope(filters)
        key = (board.preset_id, fscope)
        if ticket.sequence < self._board_latest_seq.get(key, 0):
            return
        served = board.rows[: fscope.limit]
        served_conids = tuple(r.conid for r in served)
        prev = self._boards.get(key)
        same_snap = prev is not None and prev.snapshot_id == board.snapshot_id
        if prev is not None and not same_snap:
            self._record_board_removals(key, prev.served_conids, served_conids, ticket.sequence)
            self._boards_by_id.pop(prev.snapshot_id, None)
        rec = BoardScopeRecord(
            connection_id=ticket.scope.connection_id, generation=self._generation,
            preset_id=board.preset_id, filter_scope=fscope, snapshot_id=board.snapshot_id,
            state=board.state, served_conids=served_conids,
            served_symbols=tuple((r.conid, r.symbol.upper()) for r in served),
            source_as_of=board.source_as_of or board.served_at,
            fetched_mono=prev.fetched_mono if same_snap and prev is not None else self._mono(),
            sequence=ticket.sequence,
        )
        self._boards[key] = rec
        self._boards.move_to_end(key)
        self._boards_by_id[rec.snapshot_id] = rec
        self._put_bounded_seq(self._board_latest_seq, key, ticket.sequence, MAX_BOARD_SCOPES)
        self._prune_boards()

    def _record_board_removals(
        self, key: tuple[str, FilterScopeSnapshot], prev_conids: tuple[int, ...], new_conids: tuple[int, ...], seq: int,
    ) -> None:
        present = set(new_conids)
        for conid in prev_conids:
            if conid not in present:
                akey = (key[0], key[1], conid)
                self._board_absence_seq[akey] = seq
                self._board_absence_seq.move_to_end(akey)
                while len(self._board_absence_seq) > MAX_ABSENCE_TRACKING:
                    _, evicted = self._board_absence_seq.popitem(last=False)
                    self._min_valid_seq = max(self._min_valid_seq, evicted)

    def _prune_boards(self) -> None:
        now_mono = self._mono()
        expired = [k for k, v in self._boards.items() if now_mono - v.fetched_mono >= BOARD_TTL_SEC]
        for key in expired:
            rec = self._boards.pop(key, None)
            if rec is not None:
                self._boards_by_id.pop(rec.snapshot_id, None)
        while len(self._boards) > MAX_BOARD_SCOPES:
            _, rec = self._boards.popitem(last=False)
            self._boards_by_id.pop(rec.snapshot_id, None)

    def record_rows(self, ticket: Ticket, batch: EvidenceBatch, provenance: RowBatchProvenance) -> EvidenceBatch:
        """Record final evaluated rows and errors, returning a copy with optional evidence_refs."""
        if not self._ticket_is_current(ticket):
            return self._strip_row_refs(batch)
        assert ticket.scope is not None
        if batch.connection_id != ticket.scope.connection_id:
            return self._strip_row_refs(batch)
        for err in batch.errors:
            self._supersede_conid(err.conid, ticket.sequence)
        now_utc, now_mono = self._now_utc(), self._mono()
        new_items = [
            item.model_copy(update={"evidence_ref": self._record_one_row(ticket, batch, item, provenance, now_utc, now_mono)})
            for item in batch.items
        ]
        return batch.model_copy(update={"items": new_items})

    def _strip_row_refs(self, batch: EvidenceBatch) -> EvidenceBatch:
        return batch.model_copy(
            update={"items": [item.model_copy(update={"evidence_ref": None}) for item in batch.items]}
        )

    def _supersede_conid(self, conid: int, seq: int) -> None:
        if seq < self._row_latest_seq.get(conid, 0):
            return
        self._put_bounded_seq(self._row_latest_seq, conid, seq, MAX_SEQ_TRACKING)
        old_ref = self._active_row_ref.pop(conid, None)
        if old_ref is not None:
            self._rows.pop(old_ref, None)

    def _record_one_row(
        self, ticket: Ticket, batch: EvidenceBatch, item: Evidence, provenance: RowBatchProvenance,
        now_utc: datetime, now_mono: float,
    ) -> str | None:
        if ticket.sequence < self._row_latest_seq.get(item.conid, 0):
            return None
        row_prov = provenance.rows_by_conid.get(item.conid)
        rec = (
            self._build_row_record(ticket, batch, item, provenance.assessment_session, row_prov, now_utc, now_mono)
            if row_prov is not None else None
        )
        if rec is None:
            self._supersede_conid(item.conid, ticket.sequence)
            return None
        self._put_bounded_seq(self._row_latest_seq, item.conid, ticket.sequence, MAX_SEQ_TRACKING)
        existing_ref = self._active_row_ref.get(item.conid)
        if existing_ref is not None:
            existing = self._rows.get(existing_ref)
            if (
                existing is not None and existing.content_digest == rec.content_digest
                and existing.valid_until_utc > now_utc and existing.valid_until_mono > now_mono
            ):
                self._rows.move_to_end(existing_ref)
                return existing.evidence_ref
            self._rows.pop(existing_ref, None)
        self._evict_rows_if_needed(now_utc, now_mono)
        self._rows[rec.evidence_ref] = rec
        self._active_row_ref[item.conid] = rec.evidence_ref
        return rec.evidence_ref

    def _build_row_record(
        self, ticket: Ticket, batch: EvidenceBatch, item: Evidence, assessment_session: str | None,
        row_prov: RowProvenance, now_utc: datetime, now_mono: float,
    ) -> RowEvidenceRecord | None:
        today_et = now_utc.astimezone(_ET_ZONE).date()
        scan_d, valid_until, checked = parse_iso_date(batch.session_date), parse_utc(item.valid_until), parse_utc(batch.checked_at)
        if checked is None or checked > now_utc or scan_d != today_et or valid_until is None or valid_until <= now_utc:
            return None
        daily_d = parse_iso_date(item.daily_as_of) if item.daily_as_of is not None else None
        if daily_d is None or daily_d > scan_d:
            return None
        if item.rs_percentile is not None and finite_float(item.rs_percentile) is None:
            return None
        if item.analysis.get("conid") != item.conid:
            return None
        posture: Posture | None = batch.posture if batch.posture in VALID_POSTURES else None
        playbooks = extract_verified_playbooks(item.analysis, posture)
        setup_playbooks = project_setup_playbooks(item.analysis, PLAYBOOK_RULES)
        board = self._boards_by_id.get(batch.snapshot_id or "")
        preset = board.preset_id if board and board.filter_scope == row_prov.filter_scope else None
        remaining = max(0.0, (valid_until - now_utc).total_seconds())
        digest = compute_row_content_digest(
            batch, item, assessment_session, row_prov.filter_scope, row_prov.sources,
            posture, playbooks, setup_playbooks, row_prov.orb_spread_valid_until_utc,
        )
        return RowEvidenceRecord(
            evidence_ref=f"ev_{secrets.token_urlsafe(24)}", connection_id=batch.connection_id,
            generation=self._generation, conid=item.conid, symbol=item.symbol.upper(),
            sector_etf=item.sector_etf, sector_source=item.sector_source,
            rs_percentile=finite_float(item.rs_percentile), filter_state=item.filter_state,
            filter_scope=row_prov.filter_scope, snapshot_id=batch.snapshot_id, broker_preset=preset,
            sources=row_prov.sources, scan_session=batch.session_date,
            daily_as_of=item.daily_as_of, intraday_as_of=item.intraday_as_of,
            posture=posture, assessment_session=assessment_session,
            rules_revision=batch.rules_revision, leader_revision=batch.leader_revision,
            verified_playbooks=playbooks, setup_playbooks=setup_playbooks, valid_until_utc=valid_until,
            valid_until_mono=now_mono + remaining,
            orb_spread_valid_until_utc=row_prov.orb_spread_valid_until_utc,
            orb_spread_valid_until_mono=row_prov.orb_spread_valid_until_mono,
            content_digest=digest, sequence=ticket.sequence,
        )

    def _evict_rows_if_needed(self, now_utc: datetime, now_mono: float) -> None:
        if len(self._rows) < MAX_ROW_VERSIONS:
            return
        expired = [
            ref for ref, rec in self._rows.items()
            if rec.valid_until_utc <= now_utc or rec.valid_until_mono <= now_mono
        ]
        for ref in expired:
            self._remove_row_ref(ref)
        while len(self._rows) >= MAX_ROW_VERSIONS:
            oldest_ref, _ = self._rows.popitem(last=False)
            self._drop_row_index(oldest_ref)

    def _remove_row_ref(self, ref: str) -> None:
        rec = self._rows.pop(ref, None)
        if rec is not None and self._active_row_ref.get(rec.conid) == ref:
            self._active_row_ref.pop(rec.conid, None)

    def _drop_row_index(self, ref: str) -> None:
        for conid, active_ref in list(self._active_row_ref.items()):
            if active_ref == ref:
                self._active_row_ref.pop(conid, None)
                break

    def record_sectors(self, ticket: Ticket, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Validate and record a sector rotation strip, returning copies with optional sector_ref."""
        if not self._ticket_is_current(ticket) or ticket.sequence < self._sector_latest_seq:
            return [{**row, "sector_ref": None} for row in rows]
        assert ticket.scope is not None
        now_utc, now_mono = self._now_utc(), self._mono()
        parsed = self._parse_sector_strip(rows, now_utc) if rows else None
        self._sector_latest_seq = ticket.sequence
        if parsed is None:
            self._sectors.clear()
            self._active_sector_ref = None
            return [{**row, "sector_ref": None} for row in rows]
        session_date, observations, digest = parsed
        reused = self._reuse_or_supersede_sector(digest, now_utc, now_mono)
        if reused is not None:
            return [{**row, "sector_ref": reused} for row in rows]
        self._evict_sectors_if_needed(now_utc, now_mono)
        ref = f"sr_{secrets.token_urlsafe(24)}"
        self._sectors[ref] = SectorStripRecord(
            sector_ref=ref, connection_id=ticket.scope.connection_id, generation=self._generation,
            session_date=session_date, observations=observations,
            valid_until_utc=now_utc + timedelta(seconds=SECTOR_TTL_SEC),
            valid_until_mono=now_mono + SECTOR_TTL_SEC, content_digest=digest, sequence=ticket.sequence,
        )
        self._active_sector_ref = ref
        return [{**row, "sector_ref": ref} for row in rows]

    def _reuse_or_supersede_sector(self, digest: str, now_utc: datetime, now_mono: float) -> str | None:
        if self._active_sector_ref is None:
            return None
        active = self._sectors.get(self._active_sector_ref)
        if (
            active is not None and active.content_digest == digest
            and active.valid_until_utc > now_utc and active.valid_until_mono > now_mono
        ):
            self._sectors.move_to_end(active.sector_ref)
            return active.sector_ref
        self._sectors.pop(self._active_sector_ref, None)
        self._active_sector_ref = None
        return None

    def _parse_sector_strip(
        self, rows: list[dict[str, Any]], now_utc: datetime
    ) -> tuple[str, tuple[SectorObservationRecord, ...], str] | None:
        today_et = now_utc.astimezone(_ET_ZONE).date()
        obs: list[SectorObservationRecord] = []
        session_dates: set[str] = set()
        seen_symbols: set[str] = set()
        for row in rows:
            if not isinstance(row, dict):
                return None
            sym = str(row.get("symbol") or "").strip().upper()
            if not sym or sym in seen_symbols:
                return None
            seen_symbols.add(sym)
            if row.get("coverage") == "available":
                val, sdate = finite_float(row.get("rs_1w")), parse_iso_date(row.get("session_date"))
                if val is None or sdate is None or sdate > today_et:
                    return None
                iso = sdate.isoformat()
                session_dates.add(iso)
                obs.append(SectorObservationRecord(symbol=sym, rs_1w=val, session_date=iso, coverage="available"))
            else:
                obs.append(SectorObservationRecord(symbol=sym, rs_1w=None, session_date=None, coverage="missing"))
        if len(session_dates) != 1:
            return None
        session_date = next(iter(session_dates))
        obs.sort(key=lambda item: item.symbol)
        digest = canonical_digest({
            "session_date": session_date,
            "observations": [o.model_dump(mode="json") for o in obs],
        })
        return session_date, tuple(obs), digest

    def _evict_sectors_if_needed(self, now_utc: datetime, now_mono: float) -> None:
        if len(self._sectors) < MAX_SECTOR_VERSIONS:
            return
        expired = [ref for ref, rec in self._sectors.items() if rec.valid_until_utc <= now_utc or rec.valid_until_mono <= now_mono]
        for ref in expired:
            self._sectors.pop(ref, None)
            if self._active_sector_ref == ref:
                self._active_sector_ref = None
        while len(self._sectors) >= MAX_SECTOR_VERSIONS:
            oldest_ref, _ = self._sectors.popitem(last=False)
            if self._active_sector_ref == oldest_ref:
                self._active_sector_ref = None

    def _put_bounded_seq(self, store: OrderedDict[Any, int], key: Any, seq: int, limit: int) -> None:
        store[key] = seq
        store.move_to_end(key)
        while len(store) > limit:
            _, evicted = store.popitem(last=False)
            self._min_valid_seq = max(self._min_valid_seq, evicted)

    def resolve(
        self, selection: ComparisonSelection, scope: RegistryScopeGuard | None,
        now: datetime | None = None, *, scanner: Any = None,
        rs_conids: set[int] | None = None, watchlist_conids: set[int] | None = None,
        require_fresh_spread: bool = True, allow_filtered_review: bool = False,
    ) -> ResolvedEvidence:
        """Resolve submitted opaque refs against active generation, expiry, and source membership."""
        if scope is None or self._active_scope != scope or scope.connection_id != selection.connection_id:
            return ResolvedEvidence(ok=False, reason="evidence_unavailable")
        now_utc, now_mono = now or self._now_utc(), self._mono()
        rows = self._lookup_rows(selection, now_utc, now_mono, require_fresh_spread=require_fresh_spread)
        if rows is None:
            return ResolvedEvidence(ok=False, reason="evidence_unavailable")
        if len({r.conid for r in rows}) != len(rows):
            return ResolvedEvidence(ok=False, reason="invalid_selection")
        sector_strip = self._lookup_sector(selection.sector_ref, now_utc, now_mono)
        if selection.sector_ref is not None and sector_strip is None:
            return ResolvedEvidence(ok=False, reason="evidence_unavailable")
        board_check = self._resolve_board_context(selection, scanner, now_mono)
        if board_check is False:
            return ResolvedEvidence(ok=False, reason="evidence_unavailable")
        active_board = board_check if isinstance(board_check, BoardScopeRecord) else None
        inspect_filtered = allow_filtered_review and len(rows) == 1
        memberships = [self._membership(r, active_board, rs_conids, watchlist_conids, inspect_filtered) for r in rows]
        if not all(self._qualifies(m, selection.source) for m in memberships):
            return ResolvedEvidence(ok=False, reason="evidence_unavailable")
        rows = tuple(r.model_copy(update={"sources": m}) for r, m in zip(rows, memberships))
        deadlines = [r.valid_until_utc for r in rows]
        if sector_strip is not None:
            deadlines.append(sector_strip.valid_until_utc)
        if active_board is not None:
            deadlines.append(now_utc + timedelta(seconds=max(0.0, BOARD_TTL_SEC - (now_mono - active_board.fetched_mono))))
        return ResolvedEvidence(
            ok=True, rows=rows, sector_strip=sector_strip,
            effective_filter_scope=active_board.filter_scope if active_board is not None else None,
            broker_preset=active_board.preset_id if active_board else None,
            valid_until_utc=min(deadlines),
        )

    def _lookup_single_row(
        self, selection: SetupEvidenceSelection, conid: int, now_utc: datetime, now_mono: float,
    ) -> RowEvidenceRecord | None:
        rows = self._lookup_rows(selection, now_utc, now_mono, require_fresh_spread=False)
        if rows is not None:
            return rows[0]
        if selection.selected_ref in self._rows:
            return None
        active_ref = self._active_row_ref.get(conid)
        rec = self._rows.get(active_ref) if active_ref else None
        if (
            rec is not None and rec.conid == conid and rec.generation == self._generation
            and rec.connection_id == selection.connection_id
            and rec.valid_until_utc > now_utc and rec.valid_until_mono > now_mono
        ):
            return rec
        return None

    def resolve_single_setup(
        self, selection: SetupEvidenceSelection, conid: int, scope: RegistryScopeGuard | None,
        now: datetime | None = None, *, scanner: Any = None,
        rs_conids: set[int] | None = None, watchlist_conids: set[int] | None = None,
        allow_filtered_review: bool = False,
    ) -> ResolvedEvidence:
        """Resilient single-setup lookup: soft-degrades expired sector/board refs when non-broker sources qualify."""
        if scope is None or self._active_scope != scope or scope.connection_id != selection.connection_id:
            return ResolvedEvidence(ok=False, reason="evidence_unavailable")
        now_utc, now_mono = now or self._now_utc(), self._mono()
        row = self._lookup_single_row(selection, conid, now_utc, now_mono)
        if row is None:
            return ResolvedEvidence(ok=False, reason="evidence_unavailable")
        sector_strip = (
            self._lookup_sector(selection.sector_ref, now_utc, now_mono)
            or self._lookup_sector(self._active_sector_ref, now_utc, now_mono)
        )
        board_check = self._resolve_board_context(selection, scanner, now_mono)
        if board_check is False and selection.source == "broker":
            return ResolvedEvidence(ok=False, reason="evidence_unavailable")
        active_board = board_check if isinstance(board_check, BoardScopeRecord) else None
        allow_unquoted = allow_filtered_review or selection.source != "broker"
        membership = self._membership(row, active_board, rs_conids, watchlist_conids, allow_unquoted, allow_missing=selection.source != "broker")
        if not self._qualifies(membership, selection.source):
            return ResolvedEvidence(ok=False, reason="evidence_unavailable")
        updated = row.model_copy(update={"sources": membership})
        deadlines = [updated.valid_until_utc]
        if active_board is not None and membership.broker and not (membership.leaders or membership.watchlists):
            deadlines.append(now_utc + timedelta(seconds=max(0.0, BOARD_TTL_SEC - (now_mono - active_board.fetched_mono))))
        return ResolvedEvidence(
            ok=True, rows=(updated,), sector_strip=sector_strip,
            effective_filter_scope=active_board.filter_scope if active_board is not None else None,
            broker_preset=active_board.preset_id if active_board else None,
            valid_until_utc=min(deadlines),
        )

    def _lookup_rows(
        self, selection: ComparisonSelection, now_utc: datetime, now_mono: float, *, require_fresh_spread: bool,
    ) -> tuple[RowEvidenceRecord, ...] | None:
        refs = (selection.selected_ref, *selection.peer_refs)
        out: list[RowEvidenceRecord] = []
        for ref in refs:
            rec = self._rows.get(ref)
            if (
                rec is None or rec.generation != self._generation
                or rec.connection_id != selection.connection_id
                or self._active_row_ref.get(rec.conid) != ref
                or (require_fresh_spread and selection.playbook_id == "orb" and (
                    rec.orb_spread_valid_until_mono is None or rec.orb_spread_valid_until_mono <= now_mono
                ))
                or rec.valid_until_utc <= now_utc or rec.valid_until_mono <= now_mono
            ):
                return None
            out.append(rec)
        return tuple(out)

    def _lookup_sector(self, sector_ref: str | None, now_utc: datetime, now_mono: float) -> SectorStripRecord | None:
        if sector_ref is None:
            return None
        rec = self._sectors.get(sector_ref)
        if (
            rec is None or rec.generation != self._generation
            or self._active_sector_ref != sector_ref
            or rec.valid_until_utc <= now_utc or rec.valid_until_mono <= now_mono
        ):
            return None
        return rec

    def _resolve_board_context(self, selection: ComparisonSelection, scanner: Any, now_mono: float) -> BoardScopeRecord | None | bool:
        if selection.snapshot_id is None:
            return None
        if scanner is not None:
            stored = scanner.get_snapshot(selection.connection_id, selection.snapshot_id)
            if stored is None or stored.state not in ("fresh", "partial"):
                return False
            fscope = normalize_filter_scope(stored.filters)
            latest = self._boards.get((stored.preset_id, fscope))
            if latest is None or latest.snapshot_id != selection.snapshot_id:
                return False
            return latest.model_copy(update={"fetched_mono": min(latest.fetched_mono, stored.fetched_mono)})
        rec = self._boards_by_id.get(selection.snapshot_id)
        if rec is None or now_mono - rec.fetched_mono >= BOARD_TTL_SEC:
            return False
        latest = self._boards.get((rec.preset_id, rec.filter_scope))
        return rec if latest is not None and latest.snapshot_id == rec.snapshot_id else False

    def _membership(self, row, board, rs_conids, watchlist_conids, inspect_filtered=False, allow_missing=False) -> SourceMembership:
        return SourceMembership(
            broker=self._row_qualifies_broker(row, board, inspect_filtered, allow_missing=allow_missing),
            leaders=row.sources.leaders and rs_conids is not None and row.conid in rs_conids,
            watchlists=row.sources.watchlists and watchlist_conids is not None and row.conid in watchlist_conids,
        )

    @staticmethod
    def _qualifies(membership: SourceMembership, source: str) -> bool:
        if source == "all":
            return membership.broker or membership.leaders or membership.watchlists
        return getattr(membership, source, False) is True

    def _row_qualifies_broker(
        self, row: RowEvidenceRecord, board: BoardScopeRecord | None,
        inspect_filtered: bool = False, *, allow_missing: bool = False,
    ) -> bool:
        allowed: tuple[str, ...] = ("verified",)
        if inspect_filtered:
            allowed = (*allowed, "filtered")
        if allow_missing:
            allowed = (*allowed, "missing")
        if board is None or not row.sources.broker or row.filter_state not in allowed:
            return False
        if row.filter_scope != board.filter_scope or row.broker_preset != board.preset_id:
            return False
        if dict(board.served_symbols).get(row.conid) != row.symbol:
            return False
        absence_seq = self._board_absence_seq.get((board.preset_id, board.filter_scope, row.conid))
        return not (row.sequence <= self._min_valid_seq or (absence_seq is not None and row.sequence < absence_seq))
