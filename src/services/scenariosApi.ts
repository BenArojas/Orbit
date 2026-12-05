import { sidecarRequest, sidecarStream } from "@/lib/sidecarClient";
import type {
  ScenarioBranchCreate,
  ScenarioTreeCreate,
  ScenarioTreeLiveStatus,
  ScenarioTreeRecord,
} from "@/types/scenarios";

const base = "/engine/scenarios";

export const scenariosApi = {
  list: () => sidecarRequest<{ items: ScenarioTreeRecord[] }>("GET", base),
  get: (treeId: string) => sidecarRequest<ScenarioTreeRecord>("GET", `${base}/${treeId}`),
  create: (body: ScenarioTreeCreate) => sidecarRequest<ScenarioTreeRecord>("POST", base, body),
  addBranch: (treeId: string, body: ScenarioBranchCreate) =>
    sidecarRequest<ScenarioTreeRecord>("POST", `${base}/${treeId}/branches`, body),
  remove: (treeId: string) => sidecarRequest<{ deleted: boolean }>("DELETE", `${base}/${treeId}`),
  status: (treeId: string, signal?: AbortSignal) =>
    sidecarRequest<ScenarioTreeLiveStatus>("GET", `${base}/${treeId}/status`, undefined, signal),
  watchStream: (treeId: string, signal: AbortSignal) =>
    sidecarStream<ScenarioTreeLiveStatus>(`${base}/${treeId}/watch-stream`, signal),
};
