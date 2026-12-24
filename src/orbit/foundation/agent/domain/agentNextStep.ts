import type { AgentNextStep, WorkspaceAction } from "@/types/agentActions";
import type { RegisteredReview, ReviewSnapshot } from "@/types/agentReview";

export const labels: Record<WorkspaceAction, string> = {
  compareSetups: "Compare these setups",
  openWatchlists: "Choose a watchlist",
  focusTrigger: "Show the scenario trigger",
  prepareAlert: "Prepare a price alert",
  showRules: "Show me the setup rules",
  openChart: "Open the chart",
  editPlan: "Open this plan for editing",
  draftSetupPlan: "Draft sized plan on chart",
};

const SETUP_OVERRIDES: readonly WorkspaceAction[] = [
  "showRules",
  "openChart",
  "compareSetups",
  "openWatchlists",
  "draftSetupPlan",
];

function chooseAction(target: RegisteredReview, snapshot: ReviewSnapshot): WorkspaceAction | undefined {
  if (!("selection" in target)) return;
  const has = (...codes: string[]) => snapshot.findings.some(({ code }) => codes.includes(code));
  const available = (action: WorkspaceAction) => target.commands?.available.includes(action);
  switch (target.selection.kind) {
    case "chart": {
      const alert = snapshot.alert_proposal;
      if (alert && alert.conid === target.selection.conid && snapshot.valid_until && has("setup_price_distance")
          && Number.isFinite(alert.price) && alert.price > 0 && ["crosses_above", "crosses_below"].includes(alert.direction)) {
        return "prepareAlert";
      }
      if (snapshot.draft_proposal && available("draftSetupPlan")) return "draftSetupPlan";
      return;
    }
    case "scenario":
      if (has("scenario_branch")) return "focusTrigger";
      return;
    case "setup":
      if (has("setup_rules_failed")) return "showRules";
      if (has("setup_rules_missing")) return available("openWatchlists") ? "openWatchlists" : "showRules";
      if (has("setup_rules_passed") && available("compareSetups")) return "compareSetups";
      if (has("setup_rules_passed") && snapshot.draft_proposal && available("draftSetupPlan")) return "draftSetupPlan";
      if (has("setup_rules_passed", "setup_chart_observation", "setup_price_distance")) return "openChart";
      return;
    case "plan":
      if (has("planned_risk", "size_below_minimum", "plan_mechanics", "size_unverified")) return "editPlan";
  }
}

export function agentNextStep(
  target: RegisteredReview,
  snapshot?: ReviewSnapshot,
  now = Date.now(),
  choice?: WorkspaceAction | null,
): AgentNextStep | undefined {
  if (!snapshot?.review_id || snapshot.status !== "ready") return;
  if (snapshot.valid_until !== null && !(Date.parse(snapshot.valid_until) > now)) return;
  const defaultAction = chooseAction(target, snapshot);
  const action = choice === undefined ? defaultAction : choice;
  if (action !== defaultAction && (!("selection" in target) || target.selection.kind !== "setup"
      || !action || !SETUP_OVERRIDES.includes(action))) return;
  if (!action || !target.commands?.available.includes(action)) return;
  const proposal = snapshot.alert_proposal;
  if (action === "prepareAlert" && proposal) {
    const direction = proposal.direction === "crosses_above" ? "above" : "below";
    return { action, label: `Prepare alert ${direction} $${proposal.price}` };
  }
  return { action, label: labels[action] };
}
