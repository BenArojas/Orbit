import type { Candidate } from "@/orbit/foundation/ideas/api";
import type { Draft, Plan } from "@/orbit/foundation/plans/api";

export type ChartPlanInstrument = Pick<Candidate, "symbol" | "conid" | "name">;

export interface ChartPlanDraftFields {
  symbol: string;
  conid: number;
  entry: string;
  stop: string;
  riskBudget: string;
  targets: string[];
  trigger: string;
  horizon: Draft["horizon"];
  playbook: Draft["playbook"];
  watching: boolean;
  entryExpiresAt: string | null;
  direction?: "long" | "short";
  executionStyle?: "standard" | "adaptive_normal" | "adaptive_urgent" | "midprice";
  paperOnly?: boolean;
}

export interface ChartPlanDraft {
  id: string;
  revision: number;
  fields: ChartPlanDraftFields;
  reason: string | null;
}

export interface ChartPlanDraftSave {
  basedOn: number | null;
  fields: ChartPlanDraftFields;
}

export type ChartPlanDraftResult =
  | { status: "working"; draft: ChartPlanDraft; reason: string }
  | { status: "verified"; plan: Plan };

export type ChartPlanSizeRequest = Pick<ChartPlanDraftFields, "conid" | "entry" | "stop" | "riskBudget" | "direction">;
