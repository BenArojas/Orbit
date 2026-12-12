import type { Plan } from "@/orbit/foundation/plans/api";

export interface ScenarioAlternative {
  planId: string;
  label: string;
  price: string;
  condition: "above" | "below";
}

export interface ScenarioDraft {
  name: string;
  primaryPlanId: string;
  primaryLabel: string;
  alternatives: ScenarioAlternative[];
}

export interface ScenarioBuilderProps {
  plans: Plan[];
  tree?: ScenarioTreeRecord;
  onClose(savedId?: string): void;
}

export type BranchKind = "primary" | "on_target" | "on_invalidation" | "on_reclaim" | "conditional";
export type TriggerCondition = "above" | "below" | "at_level";
export type SurfaceState =
  | "watching"
  | "near_trigger"
  | "ready_for_confirmation"
  | "stop_alert"
  | "submitted"
  | "inactive";

export interface OptionLiveReprice {
  trigger_state: string;
  trigger_distance: string | null;
  stop_alert: boolean;
  underlying_price: number | null;
  bid: number | null;
  ask: number | null;
  mid: number | null;
  spread: number | null;
  liquidity_status: string;
  liquidity_warning: string | null;
  suggested_limit: string;
  contracts_for_budget: number;
  max_loss: string;
  max_profit?: string;
  estimated_payoff_at_target: string | null;
}

export interface ScenarioBranchCreate {
  plan_id: string;
  parent_node_id?: string | null;
  label: string;
  branch_kind?: BranchKind;
  trigger_price?: string | null;
  trigger_condition?: TriggerCondition | null;
}

export interface ScenarioTreeCreate {
  name: string;
  underlying_conid: number;
  underlying_symbol: string;
  primary_plan_id: string;
  primary_label?: string;
  branches?: ScenarioBranchCreate[];
}

export interface ScenarioNodeRecord {
  id: string;
  tree_id: string;
  parent_node_id: string | null;
  plan_id: string;
  label: string;
  branch_kind: BranchKind;
  trigger_price: string | null;
  trigger_condition: TriggerCondition | null;
  status: string;
  created_at: string;
}

export interface ScenarioTreeRecord {
  id: string;
  root_plan_id: string;
  name: string;
  underlying_conid: number;
  underlying_symbol: string;
  created_at: string;
  updated_at: string;
  nodes: ScenarioNodeRecord[];
}

export interface ScenarioNodeLiveState {
  node_id: string;
  plan_revision: number;
  parent_node_id: string | null;
  plan_id: string;
  label: string;
  branch_kind: BranchKind;
  surface_state: SurfaceState;
  surface_reason: string | null;
  option_live: OptionLiveReprice | null;
}

export interface ScenarioTreeLiveStatus {
  tree_id: string;
  market_data_type: string;
  valid_until: string | null;
  name: string;
  underlying_conid: number;
  underlying_symbol: string;
  underlying_price: number | null;
  checked_at: string;
  order_submission: false;
  nodes: ScenarioNodeLiveState[];
}
