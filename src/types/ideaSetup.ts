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
