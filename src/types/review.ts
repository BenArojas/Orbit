import type { MemoryStat } from "./agent";

export type TradeStoryEvent = {
  id: string; at: string | null; kind: "revision" | "submission" | "order" | "fill" | "management";
  label: string; detail: string | null;
};
export type TradeStory = {
  plan_id: string; conid: number; symbol: string | null; instrument: "stock" | "option";
  playbook: string; traded_revision: number | null; status: "open" | "closed" | "unresolved";
  closed_at: string | null; planned_risk_usd: string | null; net_realized_usd: string | null;
  realized_r: string | null; timeline: TradeStoryEvent[];
};
type BrokerActivity = { id: string; conid: number; symbol: string | null };
export type UnmatchedActivity = BrokerActivity & (
  { kind: "execution"; at: string | null; side: string; quantity: string; price: string; reason: string }
  | { kind: "position_change"; observed_from: string; observed_to: string; before: string;
      after: string; unexplained_delta: string }
);
export type ReviewSnapshot = {
  trades: TradeStory[]; playbooks: MemoryStat[]; unmatched: UnmatchedActivity[];
  memory: MemoryStat[] | null; last_reconciled_at: string | null;
};

export type ReviewExecution = Extract<UnmatchedActivity, { kind: "execution" }>;
export type ReviewPositionChange = Extract<UnmatchedActivity, { kind: "position_change" }>;
export type ReviewActivityGroup = {
  conid: number;
  symbol: string | null;
  fills: ReviewExecution[];
  changes: ReviewPositionChange[];
};
export type ReviewActivitySession = { date: string; label: string; groups: ReviewActivityGroup[] };
