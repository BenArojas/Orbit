import type { AgentAlertProposal } from "./agentReview";

export const workspaceActions = ["showRules", "openChart", "editPlan", "prepareAlert",
  "compareSetups", "openWatchlists", "focusTrigger"] as const;
export type WorkspaceAction = typeof workspaceActions[number];

export type WorkspaceHandlers = Partial<Record<Exclude<WorkspaceAction, "prepareAlert">, () => void>> & {
  prepareAlert?: (proposal: AgentAlertProposal) => boolean;
};

export interface WorkspaceCommands {
  available: readonly WorkspaceAction[];
  run: (action: WorkspaceAction, proposal?: AgentAlertProposal) => boolean;
}

export interface AgentNextStep {
  action: WorkspaceAction;
  label: string;
}
