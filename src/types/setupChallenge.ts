import type { RefObject } from "react";
import type { ProviderId } from "@/types/agent";
import type { DiscoverySourceFilter } from "@/types/ideasDiscovery";
import type { PlaybookId } from "@/orbit/foundation/ideas/api";

export type ComparisonSource = DiscoverySourceFilter;
export type CandidateAlias = "A" | "B" | "C";
export type PeerAlias = "B" | "C";
export type ObjectionCode = "peer_sector_stronger" | "peer_rs_stronger";
export type RecheckCode =
  | "recheck_next_completed_sector_session"
  | "recheck_next_published_rs_update";
export type AbstainReason = "no_supported_objection" | "model_abstained";
export type ChallengeUnavailableCode =
  | "disabled"
  | "unsupported_route"
  | "evidence_unavailable"
  | "key_unavailable"
  | "timeout"
  | "provider_error"
  | "invalid_response";
export type LimitationCode =
  | "sector_strip_omitted"
  | "sector_mapping_missing"
  | "sector_observation_missing"
  | "rs_snapshot_unavailable"
  | "rs_value_missing";

export interface ComparisonSelection {
  connection_id: string;
  selected_ref: string;
  peer_refs: string[];
  sector_ref: string | null;
  snapshot_id: string | null;
  source: ComparisonSource;
  playbook_id: PlaybookId;
}

export interface ChallengeRequest {
  selection: ComparisonSelection;
  expected_provider: ProviderId;
  expected_model: string;
  request_id: string;
}

export interface ChallengeLimitation {
  code: LimitationCode;
  alias: CandidateAlias | null;
}

export interface VerifiedFinding {
  objection_code: ObjectionCode;
  selected_alias: "A";
  peer_alias: PeerAlias;
  supporting_fact_ids: string[];
  counterpoint_fact_id: string | null;
  recheck_code: RecheckCode;
  limitations: ChallengeLimitation[];
}

export interface ChallengeReviewedReply {
  request_id: string;
  status: "reviewed";
  finding: VerifiedFinding;
  valid_until: string;
}

export interface ChallengeAbstainedReply {
  request_id: string;
  status: "abstained";
  reason: AbstainReason;
  limitations: ChallengeLimitation[];
}

export interface ChallengeChangedReply {
  request_id: string;
  status: "changed";
}

export interface ChallengeUnavailableReply {
  request_id: string;
  status: "unavailable";
  code: ChallengeUnavailableCode;
}

export type ChallengeReply =
  | ChallengeReviewedReply
  | ChallengeAbstainedReply
  | ChallengeChangedReply
  | ChallengeUnavailableReply;

export interface ChallengeAvailability {
  provider: ProviderId;
  model: string;
  capabilityKey: string;
}

export interface ChallengeCandidateBinding {
  alias: CandidateAlias;
  conid: number;
  symbol: string;
  evidenceRef: string;
  validUntilMs: number;
  sectorEtf: string | null;
  sectorStrength5d: number | null;
  rsPercentile: number | null;
  needsBroker: boolean;
}

export interface ChallengeBinding {
  fingerprint: string;
  connectionId: string;
  provider: ProviderId;
  model: string;
  capabilityKey: string;
  playbookId: PlaybookId;
  source: ComparisonSource;
  selectedRef: string;
  peerRefs: string[];
  sectorRef: string | null;
  snapshotId: string | null;
  orderedConids: number[];
  candidates: readonly ChallengeCandidateBinding[];
  requiresBoardMembership: boolean;
  expiresAtMs: number | null;
}

export type ChallengeFactorKey = "sector" | "rs";

export interface ChallengeHighlight {
  conid: number;
  factor: ChallengeFactorKey;
  tone: "objection" | "counterpoint";
  label: string;
}

export interface VerifiedChallengeView {
  requestId: string;
  objectionCode: ObjectionCode;
  selectedConid: number;
  selectedSymbol: string;
  peerConid: number;
  peerSymbol: string;
  title: string;
  leadText: string;
  detailText: string;
  counterpointText: string | null;
  recheckText: string;
  limitations: string[];
  highlights: readonly ChallengeHighlight[];
  validUntilMs: number;
}

export type ChallengeState =
  | { kind: "idle" }
  | { kind: "pending"; requestId: string }
  | { kind: "reviewed"; view: VerifiedChallengeView }
  | { kind: "abstained"; title: string; detail: string; limitations: string[] }
  | { kind: "server_changed"; detail: string }
  | { kind: "unavailable"; code: ChallengeUnavailableCode | "network"; title: string; detail: string }
  | { kind: "disabled"; title: string; detail: string };

export interface ChallengeControl {
  state: ChallengeState;
  canChallenge: boolean;
  selectedSymbol: string | null;
  reviewed: boolean;
  highlights: readonly ChallengeHighlight[];
  announcement: string;
  start: () => void;
  cancel: () => void;
  dismiss: () => void;
  actionRef: RefObject<HTMLButtonElement | null>;
}

export interface SetupChallengeProps {
  challenge: ChallengeControl;
  onRefresh?: () => void;
}
