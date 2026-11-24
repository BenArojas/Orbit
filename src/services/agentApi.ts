import { sidecarRequest } from "@/lib/sidecarClient";
import type {
  AgentReply, AgentSettings, AgentStatus, CheckIn, ProviderId, ProviderSelection, SavedThesis, Screenshot, ScreenshotCheck, ThesisInput, ThesisProposal,
} from "@/types/agent";

export const agentApi = {
  status: (signal?: AbortSignal) => sidecarRequest<AgentStatus>("GET", "/agent/status", undefined, signal),
  settings: (value: AgentSettings) => sidecarRequest<AgentSettings>("PUT", "/agent/settings", value),
  saveKey: (provider: ProviderId, key: string) => sidecarRequest<void>("PUT", `/agent/key?provider=${provider}`, { key }),
  removeKey: (provider: ProviderId) => sidecarRequest<void>("DELETE", `/agent/key?provider=${provider}`),
  turn: (message: string, connection: ProviderSelection, checkin_id?: string) =>
    sidecarRequest<AgentReply>("POST", "/agent/turn", { message, connection, checkin_id }),
  checkins: (signal?: AbortSignal) => sidecarRequest<{ items: CheckIn[] }>("GET", "/agent/check-ins", undefined, signal),
  inspect: (symbol: string, screenshot: Screenshot, connection: ProviderSelection) =>
    sidecarRequest<ScreenshotCheck>("POST", "/agent/thesis/inspect", { symbol, ...screenshot, connection }),
  propose: (value: ThesisInput) => sidecarRequest<ThesisProposal>("POST", "/agent/thesis/propose", value),
  accept: (proposal_id: string) => sidecarRequest<SavedThesis>("POST", "/agent/thesis/accept", { proposal_id, accept: true }),
};
