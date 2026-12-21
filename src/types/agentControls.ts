import type { WorkspaceAction } from "./agentActions";

export type FormControl = "entryLimit" | "protectiveStop" | "riskBudget" | "targets" | "target1" | "target2"
  | "estimatedSize" | "optionPremium" | "alertDirection" | "alertPrice" | "createAlert";
export type NativeControl = FormControl | "whySetup" | "chartButton" | "compareButton" | "priceAlert" | "editPlanButton";
export type AgentControl = WorkspaceAction | NativeControl;
export type RegisterControls = (id: string, controls: NativeControl[]) => void;
