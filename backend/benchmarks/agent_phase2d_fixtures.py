from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Literal

from models.agent_challenge import ChallengeRequest, ObjectionCode, RecheckCode
from models.agent_comparison import ComparisonSelection, PlaybookId, SourceMembership
from models.agent_runtime import AgentSettings, ProviderId, ProviderSelection
from models.discovery import Evidence, EvidenceBatch
from models.plan_engine import PlaybookSettings
from services.agent_privacy import SETTING_KEY
from services.comparison_registry import (
    ComparisonRegistry,
    RowBatchProvenance,
    RowProvenance,
    extract_scope_guard,
)
from services.discovery_evidence import _rules_revision

SCAN_SESSION = "2026-12-14"
DAILY_SESSION = "2026-12-11"
REFERENCE_TIME = datetime(2026, 12, 14, 16, tzinfo=timezone.utc)
CONNECTION = "phase2d-fixture-connection"
SYNTHETIC_ACCOUNT = "PHASE2D_LOCAL_ACCOUNT_SENTINEL"
Rule = tuple[str, float | str, float | bool | list[str]]
Mutation = Literal[
    "spread_expired", "rows_expired", "rules_changed", "member_removed",
    "reconnected", "account_changed", "deadline_elapsed",
]
Fault = Literal[
    "unknown_ref", "unknown_option", "malformed_output", "extra_claim", "duplicate_choice",
    "wrong_model", "wrong_upstream", "provider_error",
]

BOR_RULES: tuple[Rule, ...] = (
    ("above_sma_50", 105.0, 100.0),
    ("verified_recent_breakout", 3, 10),
    ("retest_distance_percent", 0.4, 1.0),
    ("daily_close_holds_level", 105.0, 104.5),
)
ORB_RULES: tuple[Rule, ...] = (
    ("news_or_earnings_gap", "PHASE2D_LOCAL_CATALYST_SENTINEL", True),
    ("opening_high_set", 100.0, 15),
    ("close_above_opening_high", 102.0, 100.0),
    ("above_session_vwap", 102.0, 101.0),
    ("spread_cents", 1.0, 3.0),
)


@dataclass(frozen=True)
class ExpectedFinding:
    peer: Literal["B", "C"]
    objection: ObjectionCode
    support: tuple[str, ...]
    counterpoint: str | None
    recheck: RecheckCode
    limitations: tuple[tuple[str, str | None], ...] = ()


@dataclass(frozen=True)
class BenchmarkCase:
    name: str
    sector: tuple[float | None, ...]
    rs: tuple[float | None, ...]
    terminal: str
    dispatches: int
    category: Literal["quality", "abstention", "lifetime", "invalid"] = "quality"
    expected: ExpectedFinding | None = None
    mutation: Mutation | None = None
    fault: Fault | None = None
    provisional: bool = False
    before_dispatch: Mutation | None = None
    playbook: PlaybookId = "bor"
    unmapped_sector: tuple[int, ...] = ()
    rs_snapshot_available: bool = True
    rubric_preference: str | None = None


SECTOR_B = ExpectedFinding(
    "B", "peer_sector_stronger", ("sector_excess_greater:B:A",), None, "recheck_next_completed_sector_session",
)
RS_B = ExpectedFinding(
    "B", "peer_rs_stronger", ("rs_greater:B:A",), None, "recheck_next_published_rs_update",
)
SECTOR_C = ExpectedFinding(
    "C", "peer_sector_stronger", ("sector_excess_greater:C:A",), None, "recheck_next_completed_sector_session",
)
RS_C = ExpectedFinding(
    "C", "peer_rs_stronger", ("rs_greater:C:A",), None, "recheck_next_published_rs_update",
)

CASES = (
    BenchmarkCase("decisive_sector", (1, 3), (85, 85), "reviewed", 1, expected=SECTOR_B),
    BenchmarkCase("decisive_rs", (1, 1), (80, 90), "reviewed", 1, expected=RS_B),
    BenchmarkCase(
        "conflicting_factors", (1, 3), (95, 85), "reviewed", 1,
        expected=ExpectedFinding(
            "B", "peer_sector_stronger", ("sector_excess_greater:B:A",),
            "rs_greater:A:B", "recheck_next_completed_sector_session",
        ),
    ),
    BenchmarkCase(
        "missing_peer_rs", (1, 3), (95, None), "reviewed", 1,
        expected=ExpectedFinding(
            "B", "peer_sector_stronger", ("sector_excess_greater:B:A",), None,
            "recheck_next_completed_sector_session", (("rs_value_missing", "B"),),
        ),
    ),
    BenchmarkCase(
        "two_eligible_peers", (1, 2, 3), (85, 80, 90), "reviewed", 1, provisional=True,
        expected=SECTOR_C, rubric_preference="corroborated_peer_then_sector",
    ),
    BenchmarkCase(
        "balanced_peer_objections", (2, 3, 1), (85, 80, 90), "abstained:model_abstained", 1,
        category="abstention", provisional=True, rubric_preference="abstain_on_countered_peers",
    ),
    BenchmarkCase(
        "tied_evidence", (1, 1), (85, 85), "abstained:no_supported_objection", 0, category="abstention",
    ),
    BenchmarkCase(
        "selected_leads", (3, 1), (95, 85), "abstained:no_supported_objection", 0, category="abstention",
    ),
    BenchmarkCase(
        "orb_spread_expired", (1, 3), (85, 85), "changed", 1,
        category="lifetime", mutation="spread_expired", playbook="orb",
    ),
    BenchmarkCase(
        "rules_changed", (1, 3), (85, 85), "changed", 1, category="lifetime", mutation="rules_changed",
    ),
    BenchmarkCase(
        "watchlist_member_removed", (1, 3), (85, 85), "changed", 1,
        category="lifetime", mutation="member_removed",
    ),
    BenchmarkCase(
        "reconnected", (1, 3), (85, 85), "changed", 1, category="lifetime", mutation="reconnected",
    ),
    BenchmarkCase(
        "unknown_evidence_ref", (1, 3), (85, 85), "unavailable:evidence_unavailable", 0,
        category="invalid", fault="unknown_ref",
    ),
    BenchmarkCase(
        "unoffered_choice_id", (1, 3), (85, 85), "unavailable:invalid_response", 1,
        category="invalid", fault="unknown_option",
    ),
    BenchmarkCase(
        "malformed_choice", (1, 3), (85, 85), "unavailable:invalid_response", 1,
        category="invalid", fault="malformed_output",
    ),
    BenchmarkCase("only_c_has_sector_objection", (1, 0, 2), (85, 80, 85), "reviewed", 1, expected=SECTOR_C),
    BenchmarkCase("only_c_has_rs_objection", (1, 1, 1), (85, 80, 90), "reviewed", 1, expected=RS_C),
    BenchmarkCase(
        "b_rs_objection_has_sector_counterpoint", (3, 1), (80, 90), "reviewed", 1,
        expected=replace(RS_B, counterpoint="sector_excess_greater:A:B"),
    ),
    BenchmarkCase(
        "c_rs_objection_has_sector_counterpoint", (2, 2, 1), (85, 85, 90), "reviewed", 1,
        expected=replace(RS_C, counterpoint="sector_excess_greater:A:C"),
    ),
    BenchmarkCase(
        "c_sector_objection_has_rs_counterpoint", (1, 1, 2), (90, 90, 85), "reviewed", 1,
        expected=replace(SECTOR_C, counterpoint="rs_greater:A:C"),
    ),
    BenchmarkCase(
        "b_missing_rs_with_neutral_c", (1, 3, 1), (95, None, 95), "reviewed", 1,
        expected=replace(SECTOR_B, limitations=(("rs_value_missing", "B"),)),
    ),
    BenchmarkCase(
        "selected_rs_missing", (1, 3), (None, 85), "reviewed", 1,
        expected=replace(SECTOR_B, limitations=(("rs_value_missing", "A"),)),
    ),
    BenchmarkCase(
        "both_rs_values_missing", (1, 3), (None, None), "reviewed", 1,
        expected=replace(SECTOR_B, limitations=(("rs_value_missing", "A"), ("rs_value_missing", "B"))),
    ),
    BenchmarkCase(
        "rs_snapshot_unavailable", (1, 3), (95, 85), "reviewed", 1, rs_snapshot_available=False,
        expected=replace(SECTOR_B, limitations=(("rs_snapshot_unavailable", None),)),
    ),
    BenchmarkCase(
        "peer_sector_unmapped", (1, None), (80, 90), "reviewed", 1, unmapped_sector=(1,),
        expected=replace(RS_B, limitations=(("sector_mapping_missing", "B"),)),
    ),
    BenchmarkCase(
        "c_sector_observation_missing", (1, 1, None), (85, 85, 90), "reviewed", 1,
        expected=replace(RS_C, limitations=(("sector_observation_missing", "C"),)),
    ),
    BenchmarkCase(
        "sector_strip_omitted", (None, None), (80, 90), "reviewed", 1,
        expected=replace(RS_B, limitations=(("sector_strip_omitted", None),)),
    ),
    BenchmarkCase(
        "zero_is_valid_and_c_ties_selected", (0, -1, 0), (0, 0, 0), "abstained:no_supported_objection", 0,
        category="abstention",
    ),
    BenchmarkCase(
        "no_comparable_factor", (None, None), (None, None), "unavailable:evidence_unavailable", 0,
        category="invalid",
    ),
    BenchmarkCase(
        "uncountered_c_sector_vs_countered_b", (1, 3, 2), (85, 80, 85), "reviewed", 1,
        expected=SECTOR_C, provisional=True, rubric_preference="prefer_uncountered_objection",
    ),
    BenchmarkCase(
        "one_peer_two_objections", (1, 3), (80, 90), "reviewed", 1,
        expected=SECTOR_B, provisional=True, rubric_preference="sector_before_rs",
    ),
    BenchmarkCase(
        "balanced_peer_objections_swapped", (2, 1, 3), (85, 90, 80), "abstained:model_abstained", 1,
        category="abstention", provisional=True, rubric_preference="abstain_on_countered_peers",
    ),
    BenchmarkCase(
        "uncountered_c_rs_vs_countered_b", (2, 3, 2), (85, 80, 90), "reviewed", 1,
        expected=RS_C, provisional=True, rubric_preference="prefer_uncountered_objection",
    ),
    BenchmarkCase(
        "two_uncountered_objections", (1, 1, 3), (85, 90, 85), "reviewed", 1,
        expected=SECTOR_C, provisional=True, rubric_preference="sector_before_rs",
    ),
    BenchmarkCase(
        "fresh_orb_with_rs_objection", (1, 1, 0), (80, 90, 70), "reviewed", 1,
        expected=RS_B, playbook="orb",
    ),
    BenchmarkCase(
        "orb_spread_stale_at_selection", (1, 3), (85, 85), "unavailable:evidence_unavailable", 0,
        category="lifetime", before_dispatch="spread_expired", playbook="orb",
    ),
    BenchmarkCase(
        "row_expired_during_review", (1, 3), (85, 85), "changed", 1,
        category="lifetime", mutation="rows_expired",
    ),
    BenchmarkCase(
        "local_account_scope_changed", (1, 3), (85, 85), "changed", 1,
        category="lifetime", mutation="account_changed",
    ),
    BenchmarkCase(
        "foreground_deadline_elapsed", (1, 3), (85, 85), "unavailable:timeout", 1,
        category="lifetime", mutation="deadline_elapsed",
    ),
    BenchmarkCase(
        "watchlist_member_gone_at_selection", (1, 3), (85, 85), "unavailable:evidence_unavailable", 0,
        category="lifetime", before_dispatch="member_removed",
    ),
    BenchmarkCase(
        "valid_choice_with_free_text", (1, 3), (85, 85), "unavailable:invalid_response", 1,
        category="invalid", fault="extra_claim",
    ),
    BenchmarkCase(
        "duplicate_choice_keys", (1, 3), (85, 85), "unavailable:invalid_response", 1,
        category="invalid", fault="duplicate_choice",
    ),
    BenchmarkCase(
        "unexpected_model", (1, 3), (85, 85), "unavailable:invalid_response", 1,
        category="invalid", fault="wrong_model",
    ),
    BenchmarkCase(
        "unexpected_upstream", (1, 3), (85, 85), "unavailable:invalid_response", 1,
        category="invalid", fault="wrong_upstream",
    ),
    BenchmarkCase(
        "upstream_error_no_retry", (1, 3), (85, 85), "unavailable:provider_error", 1,
        category="invalid", fault="provider_error",
    ),
)


@dataclass
class SyntheticMarket:
    adapter: SimpleNamespace
    db: SimpleNamespace
    rs: SimpleNamespace
    assessment: SimpleNamespace
    request: ChallengeRequest
    settings: dict[str, str]
    watchlist: set[int]
    clock: SimpleNamespace

    def mono(self) -> float:
        return self.clock.elapsed

    def now_utc(self) -> datetime:
        return REFERENCE_TIME + timedelta(seconds=self.clock.elapsed)

    def mutate(self, mutation: Mutation | None) -> None:
        elapsed = {"spread_expired": 5.5, "deadline_elapsed": 6.25, "rows_expired": 60.5}
        if mutation in elapsed:
            self.clock.elapsed = elapsed[mutation]
        elif mutation == "rules_changed":
            settings = PlaybookSettings()
            settings.bor.days += 1
            self.settings["orbit.engine.playbooks"] = settings.model_dump_json()
        elif mutation == "member_removed":
            self.watchlist.remove(102)
        elif mutation in ("reconnected", "account_changed"):
            registry = self.adapter._discovery_evidence.comparisons
            if mutation == "reconnected":
                self.adapter._connection_id = "phase2d-fixture-reconnected"
            else:
                self.adapter.connected_account_id = lambda: f"{SYNTHETIC_ACCOUNT}_SWITCHED"
            registry.observe_scope(extract_scope_guard(self.adapter))


def _playbook(playbook: PlaybookId) -> dict:
    rules = ORB_RULES if playbook == "orb" else BOR_RULES
    observations = (("market_posture", "selective", ["healthy", "selective"]), *rules)
    return {
        "id": playbook, "match": True,
        "rules": [
            {"rule": name, "value": value, "required": threshold, "pass": True, "coverage": "known"}
            for name, value, threshold in observations
        ],
    }


def _rows(case: BenchmarkCase, playbook: PlaybookId) -> list[Evidence]:
    return [
        Evidence(
            conid=101 + i, symbol=f"PHASE2D_ROW_{i}", rs_percentile=rs,
            sector_etf=None if i in case.unmapped_sector else f"PHASE2D_SECTOR_{i}",
            analysis={"conid": 101 + i, "playbooks": [_playbook(playbook)]}, daily_as_of=DAILY_SESSION,
            intraday_as_of=f"{SCAN_SESSION}T14:45:00+00:00" if playbook == "orb" else None,
            valid_until=(REFERENCE_TIME + timedelta(seconds=60)).isoformat(), filter_state="verified",
        )
        for i, rs in enumerate(case.rs)
    ]


def _publish(registry: ComparisonRegistry, guard, rows: list[Evidence], case: BenchmarkCase, playbook: PlaybookId):
    spread_utc = REFERENCE_TIME + timedelta(seconds=5) if playbook == "orb" else None
    provenance = RowBatchProvenance(
        assessment_session=DAILY_SESSION,
        rows_by_conid={
            row.conid: RowProvenance(
                sources=SourceMembership(watchlists=True),
                orb_spread_valid_until_utc=spread_utc,
                orb_spread_valid_until_mono=5.0 if spread_utc else None,
            )
            for row in rows
        },
    )
    batch = registry.record_rows(registry.begin(guard), EvidenceBatch(
        connection_id=CONNECTION, checked_at=REFERENCE_TIME.isoformat(), session_date=SCAN_SESSION,
        posture="selective", rules_revision=_rules_revision(PlaybookSettings()), leader_revision="phase2d-rs",
        items=rows, errors=[],
    ), provenance)
    sector_rows = [
        {"symbol": row.sector_etf, "rs_1w": factor, "session_date": DAILY_SESSION, "coverage": "available"}
        for row, factor in zip(rows, case.sector, strict=True)
        if row.sector_etf is not None and factor is not None
    ]
    sectors = registry.record_sectors(registry.begin(guard), sector_rows) if sector_rows else []
    selected_ref = "ev_unknown_fixture_reference_000" if case.fault == "unknown_ref" else batch.items[0].evidence_ref
    return ComparisonSelection(
        connection_id=CONNECTION, selected_ref=selected_ref,
        peer_refs=tuple(row.evidence_ref for row in batch.items[1:]),
        sector_ref=sectors[0]["sector_ref"] if sectors else None, source="watchlists", playbook_id=playbook,
    )


def _local_db(settings: dict[str, str], watchlist: set[int]) -> SimpleNamespace:
    async def get_setting(key: str) -> str | None:
        return settings.get(key)

    async def local_watchlists() -> list[dict]:
        return [{"id": "phase2d-watchlist"}]

    async def local_watchlist_rows(_watchlist_id: str) -> list[dict]:
        return [{"conid": conid} for conid in sorted(watchlist)]

    return SimpleNamespace(
        get_setting=get_setting, local_watchlists=local_watchlists, local_watchlist_rows=local_watchlist_rows,
    )


def build_market(case: BenchmarkCase, provider: ProviderId, model: str) -> SyntheticMarket:
    playbook = case.playbook
    rows = _rows(case, playbook)
    settings = {
        "orbit.engine.playbooks": PlaybookSettings().model_dump_json(),
        SETTING_KEY: AgentSettings(connection=ProviderSelection(provider=provider, model=model)).model_dump_json(),
    }
    watchlist = {row.conid for row in rows}
    assessment = SimpleNamespace(peek_current_assessment=lambda: SimpleNamespace(
        posture="selective", evidence_session=DAILY_SESSION,
    ))
    rs = SimpleNamespace(get_snapshot=lambda: SimpleNamespace(
        status="available" if case.rs_snapshot_available else "unavailable", source_revision="phase2d-rs",
        items=[SimpleNamespace(conid=row.conid, published_percentile=row.rs_percentile) for row in rows],
    ))
    adapter = SimpleNamespace(
        _connection_id=CONNECTION, is_connected=lambda: True,
        connected_account_id=lambda: SYNTHETIC_ACCOUNT,
    )

    clock = SimpleNamespace(elapsed=0.0)
    registry = ComparisonRegistry(
        now_utc=lambda: REFERENCE_TIME + timedelta(seconds=clock.elapsed), mono=lambda: clock.elapsed,
    )
    adapter._discovery_evidence = SimpleNamespace(comparisons=registry)
    selection = _publish(registry, extract_scope_guard(adapter), rows, case, playbook)
    request = ChallengeRequest(
        selection=selection, expected_provider=provider, expected_model=model,
        request_id="d0000000-0000-4000-8000-000000000002",
    )
    return SyntheticMarket(adapter, _local_db(settings, watchlist), rs, assessment, request, settings, watchlist, clock)
