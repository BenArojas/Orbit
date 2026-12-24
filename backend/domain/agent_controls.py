from collections.abc import Sequence

from models.agent_controls import STEPS
from models.agent_review import ReviewSnapshot

_LABELS = {
    "showRules": "Show me the setup rules",
    "openChart": "Open the chart",
    "editPlan": "Open this plan for editing",
    "prepareAlert": "Prepare alert",
    "compareSetups": "Compare these setups",
    "openWatchlists": "Choose a watchlist",
    "focusTrigger": "Show the scenario trigger",
    "draftSetupPlan": "Draft sized plan on chart",
    "whySetup": "Why this setup?",
    "chartButton": "Open chart",
    "compareButton": "Compare",
    "editPlanButton": "Edit plan",
    "priceAlert": "Price alert",
    "createAlert": "Create alert",
    "entryLimit": "Entry limit ($)",
    "protectiveStop": "Protective stop ($)",
    "riskBudget": "Risk budget ($)",
    "targets": "Target ($)",
    "target1": "Target 1 ($)",
    "target2": "Target 2 ($)",
    "optionPremium": "Option premium limit ($)",
    "estimatedSize": "Estimated size",
    "alertDirection": "Direction",
    "alertPrice": "Price ($)",
}
_BUTTONS = {"whySetup", "chartButton", "compareButton", "editPlanButton", "priceAlert", "createAlert"}


def _next_form(controls, snapshot):
    if "prepareAlert" in controls:
        return {"fields": ["Direction", "Price ($)"], "confirmation": "Create alert",
                "behavior": "Prefilled for the user to review. Checks five-minute closes."}
    if "draftSetupPlan" in controls:
        return {"fields": ["Entry limit ($)", "Protective stop ($)", "Risk budget ($)"],
                "computed": ["Estimated size"]}
    if not controls.intersection({"editPlan", "editPlanButton"}):
        return None
    facts = {fact for item in snapshot.findings if item.code == "plan_mechanics" for fact in item.facts}
    if "stock" in facts:
        return {"fields": ["Entry limit ($)", "Protective stop ($)", "Risk budget ($)"],
                "computed": ["Estimated size"]}
    if facts.intersection({"option", "option_spread"}):
        return {"fields": ["Option premium limit ($)", "Risk budget ($)"]}
    return None


def _supported(name, snapshot):
    if name == "prepareAlert":
        return snapshot.alert_proposal is not None and snapshot.valid_until is not None
    if name == "draftSetupPlan":
        return snapshot.draft_proposal is not None
    if name == "focusTrigger":
        return sum(f.code == "scenario_branch" and f.field == "trigger" for f in snapshot.findings) == 1
    return True


def control_context(controls: Sequence[str], snapshot: ReviewSnapshot | None = None) -> dict:
    result = {}
    visible = [name for name in controls if snapshot is None or _supported(name, snapshot)]
    for name in visible:
        if name in STEPS:
            result.setdefault("actions", {})[name] = _LABELS[name]
        elif name in _BUTTONS:
            if not STEPS.intersection(visible):
                result.setdefault("buttons", []).append(_LABELS[name])
        else:
            group = "computed" if name == "estimatedSize" else "fields"
            result.setdefault(group, []).append(_LABELS[name])
    if snapshot and (form := _next_form(set(visible), snapshot)):
        result["after_opening"] = form
    return result
