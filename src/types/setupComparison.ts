import type { RefObject } from "react";
import type { BoardSnapshot } from "@/types/marketScanner";
import type { SectorRotationRow } from "@/types/sectorRotation";
import type { DiscoveryFilters, DiscoveryRow, SelectionState } from "@/types/ideasDiscovery";
import type { PlaybookId, Posture } from "@/orbit/foundation/ideas/api";
import type { ChallengeControl } from "@/types/setupChallenge";

export type ComparisonReason =
  | "sector_mapping"
  | "sector_strength"
  | "rs_percentile"
  | "symbol_tie"
  | "conid_tie"
  | "equal";

export type ComparisonStatus = "current" | "limited" | "changed";
export type ComparisonDistanceState = "live" | "delayed" | "unavailable";

export interface RowStamp {
  conid: number;
  connectionId: string;
  snapshotId: string | null;
  checkedAt: string;
  validUntil: string | null;
  sessionDate: string | null;
  dailyAsOf: string | null;
  intradayAsOf: string | null;
  posture: string | null;
  rulesRevision: string;
  leaderRevision: string | null;
}

export interface ComparisonIdentity {
  conid: number;
  symbol: string;
  playbookId: PlaybookId;
  selected: boolean;
  rankedFirst: boolean;
  rankInCompared: number;
}

export interface ComparisonFact {
  conid: number;
  symbol: string;
  selected: boolean;
  rankedFirst: boolean;
  rankInCompared: number;
  sectorEtf: string | null;
  sectorStrength5d: number | null;
  sectorDate: string | null;
  rsPercentile: number | null;
  referenceLabel: string | null;
  referencePrice: number | null;
  distancePct: number | null;
  distanceState: ComparisonDistanceState;
  priceReceivedAt: string | null;
  playbookResult: "Pass";
  dailyAsOf: string | null;
  intradayAsOf: string | null;
}

export interface ComparisonCoverage {
  selectedEligible: boolean;
  eligiblePeers: number;
  excludedPeers: number;
  dailyAsOf: string | null;
  intradayAsOf: string | null;
  sectorDate: string | null;
  leaderRevision: string | null;
  hasSectorData: boolean;
  hasRsData: boolean;
  hasLiveDistance: boolean;
  hasDelayedQuotes: boolean;
  sourceScope: DiscoveryFilters["source"];
}

export interface ComparisonCase {
  status: "current" | "limited";
  playbookId: PlaybookId | null;
  playbookName: string | null;
  selected: ComparisonIdentity | null;
  peers: ComparisonIdentity[];
  facts: ComparisonFact[];
  decidingReason: ComparisonReason | null;
  headline: string;
  counterpoint: string | null;
  whyFirst: string | null;
  limitations: string[];
  coverage: ComparisonCoverage;
  fingerprint: string;
  expiresAtMs: number | null;
}

export interface ComparisonInput {
  connected: boolean;
  connectionId: string | null;
  board: BoardSnapshot | null;
  filters: DiscoveryFilters;
  posture: Posture | null;
  activePlaybooks: readonly PlaybookId[];
  sectors: readonly SectorRotationRow[];
  rankedVisibleRows: readonly DiscoveryRow[];
  selectedRow: DiscoveryRow | null;
  selection: SelectionState;
  metadataByConid: ReadonlyMap<number, RowStamp>;
  leaderRevision: string | null;
}

export interface ComparisonState {
  expanded: boolean;
  status: ComparisonStatus;
  activeCase: ComparisonCase;
  liveCase: ComparisonCase;
  changeReason: string | null;
  canExpand: boolean;
  compareCount: number;
  expand: () => void;
  close: () => void;
  refresh: () => void;
}

export interface SetupComparisonControl {
  expanded: boolean;
  status: ComparisonStatus;
  headline: string;
  counterpoint: string | null;
  limitations: string[];
  canExpand: boolean;
  compareCount: number;
  changeReason: string | null;
  expand: () => void;
  refresh: () => void;
  reviewed?: boolean;
  triggerRef?: RefObject<HTMLButtonElement | null>;
}

export interface SetupComparisonProps {
  comparison: ComparisonState;
  challenge?: ChallengeControl;
  closeRef?: RefObject<HTMLButtonElement | null>;
}
