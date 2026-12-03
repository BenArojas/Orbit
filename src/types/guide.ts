export type GuideSectionId =
  | "start"
  | "ideas"
  | "plans"
  | "live"
  | "review"
  | "agent";

export type GuideCalloutTone = "safety" | "tip" | "limit";

export type GuideVisualId =
  | "workflow-loop"
  | "ideas-pipeline"
  | "compare-rs"
  | "stock-sizing"
  | "watch-proximity"
  | "trusted-hold"
  | "stop-rail"
  | "live-fork-flatten"
  | "review-memory"
  | "agent-boundary";

export type GuideViewMode = "visual" | "detailed";

export interface GuideShortcut {
  keys: readonly string[];
  action: string;
  scope: string;
}

export interface GuideCallout {
  tone: GuideCalloutTone;
  label: string;
  body: string;
}

export interface GuideActionLink {
  label: string;
  to: string;
}

export interface GuideTopic {
  id: string;
  section: GuideSectionId;
  title: string;
  summary: string;
  keywords: readonly string[];
  steps: readonly string[];
  callouts?: readonly GuideCallout[];
  shortcuts?: readonly GuideShortcut[];
  openIn?: GuideActionLink;
  visual?: GuideVisualId;
}

export interface GuideSection {
  id: GuideSectionId;
  label: string;
  description: string;
  routePrefix?: string;
}

export interface GuideFilterInput {
  query: string;
  section: GuideSectionId | "all";
}

export interface GuideSearchResult {
  topics: readonly GuideTopic[];
  countsBySection: Readonly<Record<GuideSectionId, number>>;
  totalCount: number;
}
