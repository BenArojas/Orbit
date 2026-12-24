import type { AgentControl, NativeControl } from "@/types/agentControls";
import type { RegisteredReview, ReviewSnapshot } from "@/types/agentReview";
import { agentNextStep, labels } from "./agentNextStep";

export const controlLabels: Record<AgentControl, string> = {
  ...labels,
  whySetup: "Why this setup?", chartButton: "Open chart", compareButton: "Compare",
  editPlanButton: "Edit plan", priceAlert: "Price alert", entryLimit: "Entry limit ($)",
  protectiveStop: "Protective stop ($)", riskBudget: "Risk budget ($)", targets: "Target ($)",
  target1: "Target 1 ($)", target2: "Target 2 ($)", estimatedSize: "Estimated size (computed)",
  optionPremium: "Option premium limit ($)", alertDirection: "Direction",
  alertPrice: "Price ($)", createAlert: "Create alert",
};

const setup: NativeControl[] = ["whySetup", "chartButton", "compareButton"];
const alert: NativeControl[] = ["alertDirection", "alertPrice", "createAlert"];
const stock: NativeControl[] = ["entryLimit", "protectiveStop", "riskBudget", "targets", "target1", "target2", "estimatedSize"];
const option: NativeControl[] = ["optionPremium", "riskBudget"];
const setupActions = ["showRules", "openChart", "compareSetups", "openWatchlists", "draftSetupPlan"] as const;

function activeForm(visible: NativeControl[]) {
  if (visible.includes("alertPrice")) return alert;
  if (visible.includes("entryLimit")) return stock;
  if (visible.includes("optionPremium")) return option;
  return [];
}

export function agentControls(visible: NativeControl[], target?: RegisteredReview, snapshot?: ReviewSnapshot) {
  if (!target) return activeForm(visible).filter(id => visible.includes(id));
  if (!("selection" in target) || snapshot?.status !== "ready" || !snapshot.review_id) return [];
  if (snapshot.valid_until !== null && !(Date.parse(snapshot.valid_until) > Date.now())) return [];
  const controls: AgentControl[] = [];
  const step = agentNextStep(target, snapshot);
  if (step && !(step.action === "prepareAlert" && visible.includes("alertPrice"))) controls.push(step.action);
  if (target.selection.kind === "setup") {
    for (const action of target.commands?.available ?? []) {
      if ((setupActions as readonly string[]).includes(action) && action !== step?.action) {
        controls.push(action);
      }
    }
    controls.push(...setup.filter(id => visible.includes(id)));
  }
  if (target.selection.kind === "chart") {
    controls.push(...(["priceAlert" as const, ...alert]).filter(id => visible.includes(id)));
  }
  if (target.selection.kind === "plan" && target.commands?.available.includes("editPlan")) controls.push("editPlanButton");
  return controls;
}
