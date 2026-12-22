from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from domain.agent_challenge import build_options
from domain.setup_proximity import _RULE_LABELS
from models.agent_challenge import ChallengeOption
from models.agent_comparison import (
    ComparisonReadyResult,
    PlaybookId,
    RowEvidenceRecord,
    SetupPlaybookObservation,
    SetupRuleObservation,
)
from models.agent_review import ReviewFinding
from models.discovery import PriceObservation

REVIEW_CODES = frozenset({
    "setup_evidence_missing", "setup_evidence_unavailable", "setup_evidence_changed",
    "setup_comparison_balanced", "setup_comparison_objection", "setup_comparison_no_objection",
    "setup_comparison_unavailable", "setup_rules_passed", "setup_rules_failed", "setup_rules_missing",
    "setup_scanner_filtered", "setup_market_context", "setup_chart_observation", "setup_chart_observation_missing",
    "setup_price_distance", "setup_price_distance_missing", "setup_orb_spread_expired",
})
REVIEW_FACTS = frozenset({
    "chart_close_above_open", "chart_close_below_open", "chart_close_at_open", "scanner_filtered",
    "stance_healthy", "stance_selective", "stance_defensive",
    "sector_available", "sector_missing", "rs_available", "rs_missing",
    "price_above_level", "price_below_level", "price_at_level",
    *(f"rule_{rule}_{state}" for rule in _RULE_LABELS for state in ("passed", "failed", "missing")),
    *(f"peer_{alias}_{factor}_stronger" for alias in ("b", "c") for factor in ("sector", "rs")),
    *(f"peer_{alias}_{factor}_counterpoint" for alias in ("b", "c") for factor in ("sector", "rs")),
})

_LEVEL_RULE = {
    "lpb": "close_above_prior_high",
    "bo": "close_above_base_high",
    "bor": "daily_close_holds_level",
    "ath": "daily_close_holds_old_ath",
    "orb": "close_above_opening_high",
}


def _setup_playbook(playbook: dict, rules_by_playbook: dict[str, set[str]]) -> SetupPlaybookObservation | None:
    key = playbook.get("id")
    if not isinstance(key, str) or key not in rules_by_playbook:
        return None
    names = rules_by_playbook[key] | {"market_posture"}
    rules = playbook.get("rules")
    if not isinstance(rules, list) or len(rules) != len(names):
        return None
    observations = {}
    level = None
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(name := rule.get("rule"), str) or name not in names:
            return None
        if name in observations:
            return None
        result = rule.get("pass")
        state = "missing"
        if rule.get("coverage") == "known" and isinstance(result, bool):
            state = "passed" if result else "failed"
            if name == _LEVEL_RULE[key]:
                candidate = rule.get("required")
                if type(candidate) in (int, float) and math.isfinite(candidate) and candidate > 0:
                    level = candidate
        observations[name] = SetupRuleObservation(rule=name, state=state)
    return SetupPlaybookObservation(playbook_id=key, rules=tuple(observations.values()), level=level)


def project_setup_playbooks(
    analysis: dict, rules_by_playbook: dict[str, set[str]],
) -> tuple[SetupPlaybookObservation, ...]:
    playbooks = analysis.get("playbooks")
    if not isinstance(playbooks, list) or len(playbooks) > len(rules_by_playbook):
        return ()
    verified = {}
    for playbook in playbooks:
        observation = _setup_playbook(playbook, rules_by_playbook) if isinstance(playbook, dict) else None
        if observation is not None:
            if observation.playbook_id in verified:
                return ()
            verified[observation.playbook_id] = observation
    return tuple(verified[key] for key in sorted(verified))


@dataclass(frozen=True)
class SetupReviewEvidence:
    row: RowEvidenceRecord
    playbook: PlaybookId | None
    timeframe: str | None
    observation: datetime | None
    sector: float | None
    rs: float | None
    comparison: ComparisonReadyResult | None = None
    comparison_requested: bool = False
    quote: PriceObservation | None = None
    spread_expired: bool = False

    @property
    def setup_rules(self) -> SetupPlaybookObservation | None:
        return next((item for item in self.row.setup_playbooks if item.playbook_id == self.playbook), None)


def _rule_finding(evidence: SetupReviewEvidence) -> ReviewFinding:
    playbook = evidence.setup_rules
    if playbook is None:
        return ReviewFinding(
            code="setup_rules_missing", title="Playbook evidence unavailable",
            detail="Select a playbook with a current Ideas evaluation.",
            recheck="Refresh the selected setup and reopen the review.",
        )
    rules = playbook.rules
    if evidence.spread_expired:
        rules = tuple(rule.model_copy(update={"state": "missing"}) if rule.rule == "spread_cents" else rule for rule in rules)
    groups = {
        state: [_RULE_LABELS[rule.rule] for rule in rules if rule.state == state]
        for state in ("failed", "missing", "passed")
    }
    summaries = [f"{state.capitalize()}: {', '.join(labels)}" for state, labels in groups.items() if labels]
    if groups["failed"]:
        return ReviewFinding(
            code="setup_rules_failed", title="Why the setup is weaker",
            detail="The selected playbook has at least one unmet rule.",
            evidence=summaries, recheck="Recheck the unmet rules on the next verified evaluation.", severity="warning",
            facts=[f"rule_{rule.rule}_{rule.state}" for rule in rules],
        )
    return ReviewFinding(
        code="setup_rules_missing" if groups["missing"] else "setup_rules_passed",
        title="Playbook coverage is incomplete" if groups["missing"] else "Playbook rules matched",
        detail="Rule results come from the current verified setup evaluation.",
        evidence=summaries, recheck="Recheck the playbook after the next evidence refresh.",
        facts=[f"rule_{rule.rule}_{rule.state}" for rule in rules],
    )


def _market_finding(evidence: SetupReviewEvidence) -> ReviewFinding:
    row = evidence.row
    sector = (
        f"{row.sector_etf} weekly excess {evidence.sector:+.1f} percentage points"
        if evidence.sector is not None else "Sector observation unavailable"
    )
    rs = f"Published RS percentile {evidence.rs:g}" if evidence.rs is not None else "Published RS rating unavailable"
    return ReviewFinding(
        code="setup_market_context", title="Completed market evidence",
        detail=f"{row.posture.capitalize()} market stance for {row.assessment_session}.",
        evidence=[sector, rs], recheck="Recheck after the next completed market session and published RS update.",
        facts=[
            f"stance_{row.posture}",
            "sector_available" if evidence.sector is not None else "sector_missing",
            "rs_available" if evidence.rs is not None else "rs_missing",
        ],
    )


def _chart_finding(evidence: SetupReviewEvidence) -> ReviewFinding:
    if evidence.observation is None:
        return ReviewFinding(
            code="setup_chart_observation_missing", title="Chart observation unavailable",
            detail="The verified setup evidence does not contain a completed bar for this timeframe.",
            recheck="Check the completed bar for the active chart interval.",
        )
    return ReviewFinding(
        code="setup_chart_observation", title="Latest verified chart observation",
        detail=f"{evidence.timeframe} bar completed {evidence.observation.astimezone(ZoneInfo('America/New_York')):%Y-%m-%d %H:%M ET}.",
        recheck="Check the next completed bar on this timeframe.",
    )


def _price_finding(evidence: SetupReviewEvidence) -> ReviewFinding:
    structural = evidence.setup_rules
    quote = evidence.quote
    if evidence.spread_expired:
        return ReviewFinding(
            code="setup_orb_spread_expired", title="Opening-range quote expired",
            detail="Completed chart and market evidence are still available. The spread and price distance require a fresh book.",
            recheck="Wait for a verified bid and ask and refresh the setup.",
        )
    if quote is None or quote.last is None or structural is None or structural.level is None:
        return ReviewFinding(
            code="setup_price_distance_missing", title="Live price distance unavailable",
            detail="A fresh live price and a verified playbook level are both required.",
            recheck="Recheck the quote and playbook level after the next evaluation.",
        )
    distance = (quote.last / structural.level - 1) * 100
    direction = "above" if distance > 0 else ("below" if distance < 0 else "at")
    return ReviewFinding(
        code="setup_price_distance", title="Live distance to the playbook level",
        detail=f"Latest price {quote.last:g}, playbook level {structural.level:g}, distance {distance:+.2f}%.",
        evidence=[f"Quote observed {quote.received_at}"],
        recheck="Recheck against a fresh live quote.", facts=[f"price_{direction}_level"],
    )


def _objection_factor(option: ChallengeOption) -> str:
    return "sector" if option.objection_code == "peer_sector_stronger" else "rs"


def _objection_line(option: ChallengeOption, peer: str) -> str:
    factor = _objection_factor(option)
    objection = "stronger sector evidence" if factor == "sector" else "higher published RS"
    counterpoint = "higher published RS" if factor == "sector" else "stronger sector evidence"
    counter = f" The selected setup has {counterpoint}." if option.counterpoint_fact_id else ""
    return f"{peer} has {objection}.{counter}"


def _objection_facts(options: tuple[ChallengeOption, ...]) -> list[str]:
    facts = []
    for option in options:
        prefix = f"peer_{option.peer_alias.lower()}"
        factor = _objection_factor(option)
        facts.append(f"{prefix}_{factor}_stronger")
        if option.counterpoint_fact_id:
            opposite = "rs" if factor == "sector" else "sector"
            facts.append(f"{prefix}_{opposite}_counterpoint")
    return facts


def _comparison_finding(ready: ComparisonReadyResult) -> ReviewFinding:
    options = build_options(ready)
    if not options:
        return ReviewFinding(
            code="setup_comparison_no_objection", title="No verified peer objection",
            detail="The comparable factors do not show a peer advantage.",
            recheck="Recheck when the verified comparison refreshes.",
        )
    names = {candidate.alias: candidate.symbol for candidate in ready.snapshot.candidates}
    counts = Counter(option.peer_alias for option in options)
    if len(counts) > 1 and all(option.counterpoint_fact_id for option in options):
        return ReviewFinding(
            code="setup_comparison_balanced", title="The comparison is balanced",
            detail="Each peer advantage has a verified counterpoint for the selected setup.",
            evidence=sorted(_objection_line(option, names[option.peer_alias]) for option in options),
            recheck="Recheck both factors after the next completed sector session and published RS update.",
            facts=_objection_facts(options),
        )
    selected = max(options, key=lambda option: (
        counts[option.peer_alias], option.counterpoint_fact_id is None, _objection_factor(option) == "sector",
    ))
    recheck = (
        "Recheck the next completed sector session." if _objection_factor(selected) == "sector"
        else "Recheck the next published RS update."
    )
    return ReviewFinding(
        code="setup_comparison_objection", title="What weakens the selected setup",
        detail=_objection_line(selected, names[selected.peer_alias]), recheck=recheck,
        facts=_objection_facts((selected,)),
    )


def evaluate_setup(evidence: SetupReviewEvidence) -> list[ReviewFinding]:
    findings = []
    if evidence.comparison is not None:
        findings.append(_comparison_finding(evidence.comparison))
    elif evidence.comparison_requested:
        findings.append(ReviewFinding(
            code="setup_comparison_unavailable", title="Comparison evidence unavailable",
            detail="The selected setups lack a current, verified comparison for this playbook.",
            recheck="Refresh the selected playbook and peers.",
        ))
    if evidence.row.filter_state == "filtered" and evidence.playbook is None:
        findings.append(ReviewFinding(
            code="setup_scanner_filtered", title="Outside your scanner filters",
            detail="The broker returned this symbol, but it did not pass the active scanner filters.",
            facts=["scanner_filtered"], recheck="Check price, average dollar volume and daily range in Scanner.",
        ))
    else:
        findings.append(_rule_finding(evidence))
    findings.append(_market_finding(evidence))
    if evidence.timeframe is not None:
        findings.append(_chart_finding(evidence))
    if evidence.playbook is not None:
        findings.append(_price_finding(evidence))
    return findings
