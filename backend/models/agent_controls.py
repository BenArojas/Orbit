from typing import Annotated

from pydantic import Field

ControlIds = Annotated[list[Annotated[str, Field(strict=True, max_length=32)]], Field(max_length=12)]

ALERT = {"alertPrice", "alertDirection", "createAlert"}
STOCK = {"entryLimit", "protectiveStop", "targets", "target1", "target2", "estimatedSize", "riskBudget"}
OPTION = {"optionPremium", "riskBudget"}
STEPS = {
    "showRules", "openChart", "editPlan", "prepareAlert",
    "compareSetups", "openWatchlists", "focusTrigger", "draftSetupPlan",
}
REVIEW_CONTROLS = {
    "setup": {
        "showRules", "openChart", "compareSetups", "openWatchlists", "draftSetupPlan",
        "whySetup", "chartButton", "compareButton",
    },
    "chart": {"priceAlert", "prepareAlert", "draftSetupPlan"} | ALERT,
    "plan": {"editPlan", "editPlanButton"},
    "scenario": {"focusTrigger"},
}


def validate_controls(controls: list[str], kind: str | None) -> None:
    names = set(controls)
    if len(names) != len(controls) or (kind not in ("setup", "chart") and len(names & STEPS) > 1):
        raise ValueError("Duplicate or conflicting controls")
    if kind is None:
        if not any(names <= form for form in (STOCK, OPTION, ALERT)):
            raise ValueError("Unknown or mixed form controls")
    elif not names <= REVIEW_CONTROLS[kind]:
        raise ValueError("Control does not belong to this review")
    if "targets" in names and names.intersection({"target1", "target2"}):
        raise ValueError("Conflicting target fields")
    if "prepareAlert" in names and names.intersection(ALERT):
        raise ValueError("An alert form is already open")
