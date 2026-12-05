export interface ChartSessionOverlays {
  atr_14: number | null;
  pdh: number | null;
  pdl: number | null;
  pdc: number | null;
  pmh: number | null;
  pml: number | null;
  vwap: { time: number; value: number }[];
  extended_hours_included: boolean;
}

export interface ChartPlanLevelDraft {
  direction: "long" | "short";
  entry: number | null;
  stop: number | null;
  targets: number[];
  riskBudget: number | null;
  shares: number | null;
  onChangeLevel: (kind: "entry" | "stop" | "target", price: number, index?: number) => void;
}
