from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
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
from models.agent_review import AgentDraftProposal, ReviewFinding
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
            code="setup_rules_missing", title="No playbook selected",
            detail="Choose a playbook in the setup panel to inspect its rule breakdown.",
            recheck="Pick a playbook to check which rules pass or fall short.",
        )
    rules = tuple(
        r.model_copy(update={"state": "missing"}) if (evidence.spread_expired and r.rule == "spread_cents") else r
        for r in playbook.rules
    )
    groups = {s: [_RULE_LABELS[r.rule] for r in rules if r.state == s] for s in ("failed", "missing", "passed")}
    summaries = [f"{s.capitalize()}: {', '.join(lbls)}" for s, lbls in groups.items() if lbls]
    facts = [f"rule_{r.rule}_{r.state}" for r in rules]
    if groups["failed"]:
        unmet = ", ".join(groups["failed"])
        return ReviewFinding(
            code="setup_rules_failed", title=f"{len(groups['passed'])} of {len(rules)} playbook rules pass",
            detail=f"Held back by: {unmet}.", evidence=summaries,
            recheck=f"Watch whether {unmet.lower()} improves on completed bars.", severity="warning", facts=facts,
        )
    if groups["missing"]:
        missing_names = ", ".join(groups["missing"])
        return ReviewFinding(
            code="setup_rules_missing", title="Playbook data is still incomplete",
            detail=f"Waiting on: {missing_names}.", evidence=summaries,
            recheck=f"Verify {missing_names.lower()} before relying on this setup.", facts=facts,
        )
    return ReviewFinding(
        code="setup_rules_passed", title=f"All {len(rules)} playbook rules pass",
        detail="Confirmed on completed bars.", evidence=summaries, recheck="", facts=facts,
    )


def _market_finding(evidence: SetupReviewEvidence) -> ReviewFinding:
    row = evidence.row
    sector = (
        f"{row.sector_etf} 5-day excess {evidence.sector:+.1f}% vs SPY"
        if evidence.sector is not None else "Sector strength unavailable"
    )
    rs = f"Published RS {evidence.rs:g}" if evidence.rs is not None else "Published RS unavailable"
    return ReviewFinding(
        code="setup_market_context", title="Market & sector backdrop",
        detail=f"{row.posture.capitalize()} market stance ({row.assessment_session}).",
        evidence=[sector, rs], recheck="",
        facts=[
            f"stance_{row.posture}",
            "sector_available" if evidence.sector is not None else "sector_missing",
            "rs_available" if evidence.rs is not None else "rs_missing",
        ],
    )


def _chart_finding(evidence: SetupReviewEvidence) -> ReviewFinding:
    if evidence.observation is None:
        return ReviewFinding(
            code="setup_chart_observation_missing", title="No completed candle for this interval",
            detail="Switch timeframes or wait for the current bar to close.",
            recheck="Open the chart to inspect completed bars.",
        )
    return ReviewFinding(
        code="setup_chart_observation", title="Completed bar verified",
        detail=f"{evidence.timeframe} candle closed {evidence.observation.astimezone(ZoneInfo('America/New_York')):%Y-%m-%d %H:%M ET}.",
        recheck="",
    )


def _price_finding(evidence: SetupReviewEvidence) -> ReviewFinding:
    structural = evidence.setup_rules
    quote = evidence.quote
    if evidence.spread_expired:
        return ReviewFinding(
            code="setup_orb_spread_expired", title="Live bid/ask quote needed",
            detail="Completed bar and market rules are ready, but opening-range spread needs a fresh quote.",
            recheck="Wait for an active bid and ask quote.",
        )
    if quote is None or quote.last is None or structural is None or structural.level is None:
        return ReviewFinding(
            code="setup_price_distance_missing", title="Live distance to trigger unavailable",
            detail="Needs both an active quote and a playbook reference price.",
            recheck="",
        )
    distance = (quote.last / structural.level - 1) * 100
    direction = "above" if distance > 0 else ("below" if distance < 0 else "at")
    return ReviewFinding(
        code="setup_price_distance", title="Distance to reference level",
        detail=f"Last ${quote.last:g} vs ${structural.level:g} pivot ({distance:+.2f}%).",
        evidence=[], recheck="", facts=[f"price_{direction}_level"],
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
            code="setup_comparison_no_objection", title="Leads compared peers",
            detail="No compared peer beats this setup on sector strength or published RS.",
            recheck="",
        )
    names = {candidate.alias: candidate.symbol for candidate in ready.snapshot.candidates}
    counts = Counter(option.peer_alias for option in options)
    if len(counts) > 1 and all(option.counterpoint_fact_id for option in options):
        return ReviewFinding(
            code="setup_comparison_balanced", title="Trade-off across compared peers",
            detail="Each peer advantage is offset by a counterpoint in favor of the selected setup.",
            evidence=sorted(_objection_line(option, names[option.peer_alias]) for option in options),
            recheck="",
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
        code="setup_comparison_objection", title="Peer comparison trade-off",
        detail=_objection_line(selected, names[selected.peer_alias]), recheck=recheck,
        facts=_objection_facts((selected,)),
    )


def evaluate_setup(evidence: SetupReviewEvidence) -> list[ReviewFinding]:
    findings = []
    if evidence.comparison is not None:
        findings.append(_comparison_finding(evidence.comparison))
    elif evidence.comparison_requested:
        findings.append(ReviewFinding(
            code="setup_comparison_unavailable", title="Peer comparison unavailable",
            detail="Compared peers do not share a current verified evaluation for this playbook.",
            recheck="Refresh comparison in Setups.",
        ))
    if evidence.row.filter_state == "filtered" and evidence.playbook is None:
        findings.append(ReviewFinding(
            code="setup_scanner_filtered", title="Outside active scanner filters",
            detail="This stock did not meet your price, dollar-volume, or daily-swing filter.",
            facts=["scanner_filtered"], recheck="Check price, volume, and swing settings in Scanner.",
        ))
    else:
        findings.append(_rule_finding(evidence))
    findings.append(_market_finding(evidence))
    if evidence.timeframe is not None:
        findings.append(_chart_finding(evidence))
    if evidence.playbook is not None:
        findings.append(_price_finding(evidence))
    return findings


def _snap_cent(val: Decimal, mode=ROUND_CEILING) -> Decimal:
    return (val / Decimal("0.01")).to_integral_value(rounding=mode) * Decimal("0.01")


def derive_draft_proposal(evidence: SetupReviewEvidence) -> AgentDraftProposal | None:
    rules = evidence.setup_rules
    anchor = rules.level if rules and rules.level is not None else (
        evidence.quote.last if evidence.quote and evidence.quote.last else None
    )
    if anchor is None or not math.isfinite(anchor) or anchor <= 0:
        return None
    horizon = "intraday" if evidence.playbook == "orb" else "swing"
    base = Decimal(str(round(anchor, 4)))
    trigger = _snap_cent(base + Decimal("0.01"), ROUND_CEILING)
    entry = _snap_cent(trigger + Decimal("0.01"), ROUND_CEILING)
    stop_pct = Decimal("0.015") if horizon == "intraday" else Decimal("0.035")
    stop = _snap_cent(entry * (Decimal("1") - stop_pct), ROUND_FLOOR)
    if stop <= 0 or stop >= trigger:
        return None
    risk = entry - stop
    t1 = _snap_cent(entry + risk, ROUND_CEILING)
    t2 = _snap_cent(entry + Decimal("2") * risk, ROUND_CEILING)
    return AgentDraftProposal(
        conid=evidence.row.conid,
        symbol=evidence.row.symbol,
        playbook=evidence.playbook,
        horizon=horizon,
        trigger=f"{trigger:.2f}",
        entry=f"{entry:.2f}",
        stop=f"{stop:.2f}",
        targets=[f"{t1:.2f}", f"{t2:.2f}"],
    )
