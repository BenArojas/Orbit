export type AgentDockTab = "copilot" | "audit" | "brief";

export type BentoTone = "neutral" | "accent" | "up" | "warn" | "down";

export interface BentoMetricTile {
  id: string;
  label: string;
  value: string;
  sublabel?: string;
  tone?: BentoTone;
  mono?: boolean;
}

export type SeverityTone = "warn" | "down";

export interface SeverityLabel {
  text: string;
  tone: SeverityTone;
}

export interface AgentDockWidthBounds {
  readonly min: 420;
  readonly max: 540;
  readonly defaultWidth: 460;
  readonly step: 16;
}

export type DockAutoTabEvent =
  | { type: "review_requested" }
  | { type: "coaching_requested" }
  | { type: "prompt_drafted" }
  | { type: "chat_submitted" };
