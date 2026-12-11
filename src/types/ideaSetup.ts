import type { Analysis, Candidate } from "@/orbit/foundation/ideas/api";

export type SetupEvaluation = Analysis["playbooks"][number];

export interface SetupResult {
  candidate: Candidate;
  matches: SetupEvaluation[];
}

export interface NearMissResult {
  candidate: Candidate;
  evaluation: SetupEvaluation;
  proximityPct: number | null;
  missingSummary: string;
}

export interface SetupMetric {
  label: string;
  value: string;
  reference?: boolean;
}

export interface SetupEvidence {
  reason: string;
  metrics: SetupMetric[];
}

export type SetupResultFilter = "matches" | "near" | "scanned";
export type SetupScanOutcome = "matched" | "near" | "no-match" | "needs-data" | "off";

export interface SetupScanRow {
  candidate: Candidate;
  analysis?: Analysis;
  match?: SetupEvaluation;
  near?: NearMissResult;
  complete: boolean;
  issue?: string;
}
