from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from models.agent_review import ReviewFinding
from models.plan_engine import PlanDraft
from services.option_repricing import evaluate_anchor_state
from services.plan_packaging import sizing
from services.scenario_trees import _node_triggered

REVIEW_CODES = frozenset({
    "plan_mechanics", "planned_risk", "size_unverified", "size_below_minimum",
    "underlying_invalidation", "entry_expired", "quote_unknown", "quote_observed",
    "earnings_unknown", "earnings_observed", "earnings_near", "scenario_branch",
    "scenario_overlap", "scenario_link_invalid", "scenario_condition_unreachable",
    "scenario_condition_conflict", "review_target_unavailable", "anchor_condition_conflict",
})
REVIEW_FACTS = frozenset({
    "stock", "option", "option_spread", "long", "short", "intraday", "swing",
    "limit_entry", "price_trigger", "stop_risk", "premium_risk", "debit_risk",
    "up", "down", "above", "below", "at_level", "primary", "on_target", "on_invalidation",
    "on_reclaim", "conditional", "price_unknown", "price_match", "price_unmatched", "entry_expired",
    "limit_above_quote", "limit_below_quote", "limit_at_quote", "live", "delayed",
})


def finding(code: str, title: str, detail: str, recheck: str, **kwargs) -> ReviewFinding:
    return ReviewFinding(code=code, title=title, detail=detail, recheck=recheck, **kwargs)


def _mechanics(draft: PlanDraft) -> ReviewFinding:
    targets = ", ".join(map(str, draft.targets))
    if draft.instrument == "stock":
        detail = f"{draft.direction.title()} stock entry {draft.entry}, stop {draft.stop}, targets {targets}."
        detail += f" Trigger {draft.trigger}." if draft.trigger is not None else " Limit entry without a separate trigger."
    else:
        basis = "net debit" if draft.instrument == "option_spread" else "premium"
        detail = f"Long option entry capped at {draft.entry} {basis}."
    return finding("plan_mechanics", "Plan mechanics", f"{detail} Horizon: {draft.horizon}.",
                   "Review again after saving price or horizon changes.", field="entry",
                   evidence=["Saved plan revision"],
                   facts=[draft.instrument, draft.direction, draft.horizon,
                          "price_trigger" if draft.trigger is not None else "limit_entry"])


def _risk(draft: PlanDraft, tick: Decimal | None) -> ReviewFinding:
    if tick is None:
        return finding("size_unverified", "Sizing unverified", "Verified contract or tick data is unavailable.",
                       "Review again when local contract data is available.", field="risk_budget", severity="warning")
    try:
        size = sizing(draft, tick)
    except ValueError as exc:
        return finding("size_unverified", "Sizing unverified", str(exc),
                       "Check price increments and save a corrected plan.", field="entry", severity="warning")
    if not size["quantity"]:
        return finding("size_below_minimum", "Budget below one unit",
                       f"One unit risks ${size['unit_risk']} before applicable fees and slippage.",
                       "Check the entry and saved risk budget.", field="risk_budget", severity="warning")
    return finding("planned_risk", "Planned risk",
                   f"{size['quantity']} units × ${size['unit_risk']} = ${size['planned_risk']}. {size['risk_description']}.",
                   "Review again after saving risk or price changes.", field="risk_budget",
                   evidence=["Saved risk budget", "Cached contract metadata"],
                   facts=[{"stock": "stop_risk", "option": "premium_risk", "option_spread": "debit_risk"}[draft.instrument]])


def evaluate_review(
    draft: PlanDraft, *, tick: Decimal | None, price: float | None, now: datetime,
    earnings_days: int | None, quote_label: str, quote_source: str | None,
) -> tuple[ReviewFinding, ...]:
    findings = [_mechanics(draft), _risk(draft, tick)]
    if draft.option_anchor is not None:
        anchor = draft.option_anchor
        detail = f"Underlying trigger {anchor.trigger_condition} {anchor.trigger_price}, target {anchor.target_price}."
        detail += f" Invalidation at {anchor.stop_price}." if anchor.stop_price is not None else " No underlying invalidation level is saved."
        findings.append(finding("underlying_invalidation", "Underlying levels", detail,
                                "Review underlying levels separately from premium risk.", field="option_anchor",
                                facts=[anchor.direction, anchor.trigger_condition]))
        if _anchor_conflicts(anchor):
            findings.append(finding("anchor_condition_conflict", "Underlying levels conflict",
                                    "The saved trigger, target or invalidation disagrees with the underlying direction.",
                                    "Recheck the direction and underlying levels.", field="option_anchor", severity="warning"))
    if draft.entry_expires_at is not None and draft.entry_expires_at <= now:
        findings.append(finding("entry_expired", "Entry window expired", "The saved entry deadline has passed.",
                                "Revisit the entry window.", field="horizon", severity="warning"))
    if price is None:
        findings.append(finding("quote_unknown", "Quote unavailable", f"No fresh cached {quote_label} quote.",
                                "Review again when a fresh quote is available."))
    else:
        findings.append(_quote_finding(draft, price, quote_label, quote_source))
    if earnings_days is None:
        findings.append(finding("earnings_unknown", "Earnings timing unknown", "No current cached earnings date.",
                                "Verify earnings timing before relying on the plan."))
    elif 0 <= earnings_days <= 5:
        findings.append(finding("earnings_near", "Earnings approaching", f"Earnings in {earnings_days} days. Gaps can bypass stops.",
                                "Review the plan against the scheduled event.", severity="risk"))
    else:
        findings.append(finding("earnings_observed", "Cached earnings timing", f"Cached earnings date is {abs(earnings_days)} days {'away' if earnings_days >= 0 else 'past'}.",
                                "Verify the event date if the plan remains open."))
    return tuple(findings)


def _quote_finding(draft, price, quote_label, quote_source):
    facts = [quote_source]
    detail = f"Cached {quote_source} {quote_label} price {price:g}."
    if draft.instrument == "stock":
        observed = Decimal(str(price))
        position = "above" if draft.entry > observed else "below" if draft.entry < observed else "at"
        facts.append(f"limit_{position}_quote")
        detail += f" The stock entry limit is {position} that price."
        if draft.trigger is not None:
            condition = "above" if draft.direction == "long" else "below"
            matched = _node_triggered(condition, str(draft.trigger), price)
            facts.append("price_match" if matched else "price_unmatched")
            detail += " The saved trigger matches." if matched else " The saved trigger does not match."
    return finding("quote_observed", "Cached quote", detail, "Review again after the quote refreshes.",
                   evidence=["Local quote cache"], facts=facts)


@dataclass(frozen=True)
class ScenarioBranch:
    node_id: str
    kind: str
    parent_id: str | None
    condition: str | None
    threshold: str | None
    draft: PlanDraft


def _anchor_conflicts(anchor) -> bool:
    if anchor.direction == "up":
        return (anchor.trigger_condition != "above" or anchor.target_price <= anchor.trigger_price
                or (anchor.stop_price is not None and anchor.stop_price >= anchor.trigger_price))
    return (anchor.trigger_condition != "below" or anchor.target_price >= anchor.trigger_price
            or (anchor.stop_price is not None and anchor.stop_price <= anchor.trigger_price))


def _price_matches(branch: ScenarioBranch, price: float | None) -> bool:
    if branch.kind == "primary":
        return evaluate_anchor_state(branch.draft, price)["trigger_state"] == "triggered"
    return _node_triggered(branch.condition, branch.threshold, price)


def _parent_matches(branch: ScenarioBranch, parent: ScenarioBranch | None, price: float | None) -> bool:
    event = {"on_target": "target_reached", "on_invalidation": "stop_alert"}.get(branch.kind)
    if event is None or parent is None:
        return False
    return evaluate_anchor_state(parent.draft, price)["trigger_state"] == event


def _branch_finding(branch: ScenarioBranch, state: str, fact: str) -> ReviewFinding:
    condition = f" Price condition: {branch.condition.replace('_', ' ')} {branch.threshold}." if branch.condition else ""
    facts = [branch.kind, branch.draft.instrument, branch.draft.direction, fact]
    if branch.condition:
        facts.append(branch.condition)
    return finding("scenario_branch", f"{branch.kind.replace('_', ' ').capitalize()} path",
                   f"{state}{condition} Its own saved risk budget is ${branch.draft.risk_budget}.",
                   "Review again after changing this path or its linked plan.", node_id=branch.node_id,
                   field="trigger" if branch.condition else None, evidence=["Saved branch and linked plan revision"],
                   facts=facts)


def evaluate_scenario(
    branches: tuple[ScenarioBranch, ...], *, price: float | None, now: datetime,
) -> tuple[ReviewFinding, ...]:
    findings = []
    matched = []
    by_id = {branch.node_id: branch for branch in branches}
    for branch in branches:
        parent = by_id.get(branch.parent_id)
        expired = branch.draft.entry_expires_at is not None and branch.draft.entry_expires_at <= now
        if expired:
            state, fact = "Linked entry window expired.", "entry_expired"
        elif price is None:
            state, fact = "Price readiness unknown.", "price_unknown"
        elif _price_matches(branch, price) or _parent_matches(branch, parent, price):
            state, fact = f"Condition matches the cached underlying price {price:g}.", "price_match"
            matched.append(branch)
        elif branch.kind == "primary":
            state, fact = "Primary path has no matching scenario condition.", "price_unmatched"
        else:
            state, fact = f"No condition match established at the cached underlying price {price:g}.", "price_unmatched"
        findings.append(_branch_finding(branch, state, fact))
        findings.extend(_branch_gaps(branch, parent))
    if len(matched) > 1:
        findings.append(finding("scenario_overlap", "Several paths match",
                                f"{len(matched)} path conditions match. Which paths are intended to coexist?",
                                "Check the alternatives and their independent budgets before acting.", severity="warning"))
    return tuple(findings)


def _branch_gaps(branch: ScenarioBranch, parent: ScenarioBranch | None) -> list[ReviewFinding]:
    if branch.kind not in {"on_target", "on_invalidation"} or parent is None:
        return []
    anchor = parent.draft.option_anchor
    level = None if anchor is None else anchor.target_price if branch.kind == "on_target" else anchor.stop_price
    if level is None and branch.condition is None:
        return [finding("scenario_condition_unreachable", "Parent event has no monitored level",
                        "The linked parent has no monitored underlying level for this event and the branch has no price condition.",
                        "Verify the parent level and branch condition.", node_id=branch.node_id, severity="warning")]
    expects_above = anchor is not None and ((anchor.direction == "up") == (branch.kind == "on_target"))
    if level is not None and branch.condition in {"above", "below"}:
        threshold = Decimal(branch.threshold)
        opposite = branch.condition == ("below" if expects_above else "above")
        disjoint = threshold < level if expects_above else threshold > level
        if opposite and disjoint:
            return [finding("scenario_condition_conflict", "Path conditions point to different price ranges",
                            "The branch trigger and parent event cannot both match the same price. Either can activate the path.",
                            "Confirm the intended price condition.", node_id=branch.node_id, severity="warning")]
    return []
