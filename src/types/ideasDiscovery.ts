import type {
  BoardSnapshot,
  Evidence,
  PriceObservation,
  ScannerHygieneFilters,
  ScannerPresetId,
} from "@/types/marketScanner";
import type { SectorRotationRow } from "@/types/sectorRotation";
import type { Candidate, PlaybookId, Posture } from "@/orbit/foundation/ideas/api";
import type { NearMissResult, SetupEvaluation } from "@/types/ideaSetup";

export type DiscoveryBucket = "matches" | "near" | "all";
export type DiscoverySourceFilter = "all" | "broker" | "leaders" | "watchlists";
export type EvidenceStatus = "matched" | "near" | "no_match" | "missing" | "pending";
export type DiscoveryFeedStatus = "rescanning" | "paused" | "partial" | "stale" | "unavailable" | "offline";

export interface DiscoveryFilters {
  preset: ScannerPresetId;
  hygiene: ScannerHygieneFilters;
  source: DiscoverySourceFilter;
  playbook: PlaybookId | "all";
  sector: string | null;
  bucket: DiscoveryBucket;
}

export interface DiscoveryCandidate {
  conid: number;
  symbol: string;
  name: string | null;
  fromBroker: boolean;
  fromLeaders: boolean;
  fromWatchlists: boolean;
  lists: string[];
  providerRank: number | null;
  scanValue: string | null;
  rsPercentile: number | null;
}

export interface DiscoveryRow {
  candidate: DiscoveryCandidate;
  asCandidate: Candidate;
  evidence: Evidence | null;
  price: PriceObservation | null;
  status: EvidenceStatus;
  primaryPlaybook: PlaybookId | null;
  matchedPlaybooks: SetupEvaluation[];
  nearMiss: NearMissResult | null;
  sectorEtf: string | null;
  sectorStrength5d: number | null;
  dayChangePct: number | null;
  errorCode: string | null;
}

export interface SelectionState {
  selectedConid: number | null;
  chosenPlaybook: PlaybookId | null;
  droppedRow: DiscoveryRow | null;
  noLongerMatches: boolean;
}

export interface CoverageSummary {
  discovered: number;
  checked: number;
  matched: number;
  near: number;
  noMatch: number;
  missing: number;
  pending: number;
  filtered: number;
  failed: number;
  brokerCount: number;
  leaderCount: number;
  watchlistCount: number;
  deduplicatedCount: number;
}

export interface SectorAheadSummary {
  ahead: number;
  available: number;
  total: number;
  missingNames: string[];
}

export interface DiscoveryState {
  connectionId: string | null;
  connected: boolean;
  feedStatus: DiscoveryFeedStatus;
  paused: boolean;
  setPaused: (paused: boolean) => void;
  retry: () => void;
  filters: DiscoveryFilters;
  applyFilters: (next: Partial<DiscoveryFilters>) => void;
  setSector: (sector: string | null) => void;
  setBucket: (bucket: DiscoveryBucket) => void;
  board: BoardSnapshot | null;
  boardError: string | null;
  sourceAsOf: string | null;
  lastCheckedAt: string | null;
  sectors: SectorRotationRow[];
  sectorSummary: SectorAheadSummary;
  posture: Posture | null;
  activePlaybooks: PlaybookId[];
  scanner: {
    rows: DiscoveryRow[];
    page: number;
    pages: number;
    setPage: (page: number) => void;
    count: number;
    checked: number;
  };
  allRows: DiscoveryRow[];
  visibleRows: DiscoveryRow[];
  pageRows: DiscoveryRow[];
  page: number;
  pageSize: number;
  totalPages: number;
  setPage: (page: number) => void;
  selection: SelectionState;
  selectedRow: DiscoveryRow | null;
  selectConid: (conid: number) => void;
  setChosenPlaybook: (id: PlaybookId) => void;
  setInspecting: (inspecting: boolean) => void;
  pendingRanking: boolean;
  acceptRanking: () => void;
  coverage: CoverageSummary;
  announcement: string;
}

export interface DiscoveryShortlistProps {
  discovery: DiscoveryState;
}

export interface SetupPreviewProps {
  discovery: DiscoveryState;
  open: (candidate: Candidate, compare?: boolean) => void;
  onAskAboutSetup?: (candidate: Candidate, evidence?: string) => void;
}

export interface DiscoveryControlsProps {
  discovery: DiscoveryState;
  variant: "header" | "banner" | "footer";
}

export interface DiscoveryDemand {
  connectionId: string | null;
  enabled: boolean;
  snapshotId: string | null;
  revision: string;
  candidates: readonly DiscoveryCandidate[];
}

export interface EvidenceSchedule {
  due: number;
  attempted: number;
}

export interface DiscoveryEvidenceState {
  evidence: Map<number, Evidence>;
  errors: Map<number, string>;
  checked: string | null;
}
