import type { AgentControl } from "@/types/agentControls";
import type { ChatPair } from "@/types/orbitChat";
import { sidecarRequest } from "@/lib/sidecarClient";
import type {
  AgentModelCatalog, AgentReply, AgentWorkspace, AgentSettings, AgentStatus, CheckIn, CritiqueRequest, CritiqueResponse,
  DebriefRequest, DebriefResponse, ProviderId, ProviderSelection, SavedThesis,
  Screenshot, ScreenshotCheck, ThesisInput, ThesisProposal,
} from "@/types/agent";
import type { ChallengeReply, ChallengeRequest } from "@/types/setupChallenge";
import type { ReviewResponse, ReviewSelection, ReviewSnapshot } from "@/types/agentReview";

export const agentApi = {
  status: (signal?: AbortSignal) => sidecarRequest<AgentStatus>("GET", "/agent/status", undefined, signal),
  models: (provider: ProviderId, signal?: AbortSignal) =>
    sidecarRequest<AgentModelCatalog>("GET", `/agent/models?provider=${provider}`, undefined, signal),
  settings: (value: AgentSettings) => sidecarRequest<AgentSettings>("PUT", "/agent/settings", value),
  saveKey: (provider: ProviderId, key: string) => sidecarRequest<void>("PUT", `/agent/key?provider=${provider}`, { key }),
  removeKey: (provider: ProviderId) => sidecarRequest<void>("DELETE", `/agent/key?provider=${provider}`),
  turn: (message: string, connection: ProviderSelection, checkin_id?: string, signal?: AbortSignal, workspace?: AgentWorkspace, history?: ChatPair[], controls?: AgentControl[]) =>
    sidecarRequest<AgentReply>("POST", "/agent/turn", { message, connection, checkin_id, workspace, history, controls }, signal),
  critique: (body: CritiqueRequest) =>
    sidecarRequest<CritiqueResponse>("POST", "/agent/critique", body),
  review: (selection: ReviewSelection, signal: AbortSignal) =>
    sidecarRequest<ReviewResponse>("POST", "/agent/critique", { selection }, signal),
  explainReview: (message: string, connection: ProviderSelection, selection: ReviewSelection, review_id: string, signal: AbortSignal, review_history?: ChatPair[], controls?: AgentControl[]) =>
    sidecarRequest<AgentReply & { review?: ReviewSnapshot }>("POST", "/agent/turn", { message, connection, selection, review_id, review_history, controls }, signal),
  debrief: (body: DebriefRequest) =>
    sidecarRequest<DebriefResponse>("POST", "/agent/debrief", body),
  checkins: (signal?: AbortSignal) => sidecarRequest<{ items: CheckIn[] }>("GET", "/agent/check-ins", undefined, signal),
  inspect: (symbol: string, screenshot: Screenshot, connection: ProviderSelection) =>
    sidecarRequest<ScreenshotCheck>("POST", "/agent/thesis/inspect", { symbol, ...screenshot, connection }),
  propose: (value: ThesisInput) => sidecarRequest<ThesisProposal>("POST", "/agent/thesis/propose", value),
  accept: (proposal_id: string) => sidecarRequest<SavedThesis>("POST", "/agent/thesis/accept", { proposal_id, accept: true }),
  challengeComparison: (body: ChallengeRequest, signal: AbortSignal) =>
    sidecarRequest<ChallengeReply>("POST", "/agent/comparison/challenge", body, signal),
};
