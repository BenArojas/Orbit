export type RoutinePhase = "pre_market" | "open" | "close";

export interface RoutineStep {
  id: string;
  phase: RoutinePhase;
  title: string;
  description: string;
  path: string;
  ctaLabel: string;
}
