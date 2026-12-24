import type { AgentAlertProposal, AgentDraftProposal } from "./agentReview";

export const workspaceActions = [
  "showRules",
  "openChart",
  "editPlan",
  "prepareAlert",
  "compareSetups",
  "openWatchlists",
  "focusTrigger",
  "draftSetupPlan",
] as const;
export type WorkspaceAction = typeof workspaceActions[number];

export type WorkspaceHandlers = Partial<
  Record<Exclude<WorkspaceAction, "prepareAlert" | "editPlan" | "draftSetupPlan">, () => void>
> & {
  editPlan?: (riskBudget?: string) => void;
  prepareAlert?: (proposal: AgentAlertProposal) => boolean;
  draftSetupPlan?: (proposal?: AgentDraftProposal) => void;
};

export interface WorkspaceCommands {
  available: readonly WorkspaceAction[];
  run: (
    action: WorkspaceAction,
    proposal?: AgentAlertProposal,
    riskBudget?: string,
    draftProposal?: AgentDraftProposal,
  ) => boolean;
}

export interface AgentNextStep {
  action: WorkspaceAction;
  label: string;
}
