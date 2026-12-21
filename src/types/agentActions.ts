import type { AgentAlertProposal } from "./agentReview";

export const workspaceActions = ["showRules", "openChart", "editPlan", "prepareAlert",
  "compareSetups", "openWatchlists", "focusTrigger"] as const;
export type WorkspaceAction = typeof workspaceActions[number];

export type WorkspaceHandlers = Partial<Record<Exclude<WorkspaceAction, "prepareAlert" | "editPlan">, () => void>> & {
  editPlan?: (riskBudget?: string) => void;
  prepareAlert?: (proposal: AgentAlertProposal) => boolean;
};

export interface WorkspaceCommands {
  available: readonly WorkspaceAction[];
  run: (action: WorkspaceAction, proposal?: AgentAlertProposal, riskBudget?: string) => boolean;
}

export interface AgentNextStep {
  action: WorkspaceAction;
  label: string;
}
