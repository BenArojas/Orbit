import { sidecarRequest } from "@/lib/sidecarClient";
import type { Size } from "@/orbit/foundation/plans/api";
import type {
  ChartPlanDraft, ChartPlanDraftResult, ChartPlanDraftSave, ChartPlanSizeRequest,
} from "@/types/chartPlanDraft";

export const CHART_PLAN_DRAFTS_KEY = ["chart-plan-drafts"] as const;
const path = "/engine/chart-drafts";

export const chartPlanDrafts = {
  list: ({ signal }: { signal: AbortSignal }) =>
    sidecarRequest<{ items: ChartPlanDraft[] }>("GET", path, undefined, signal),
  save: (id: string, request: ChartPlanDraftSave) =>
    sidecarRequest<ChartPlanDraftResult>("PUT", `${path}/${id}`, request),
  size: (request: ChartPlanSizeRequest, signal: AbortSignal) =>
    sidecarRequest<Size>("POST", `${path}/size`, request, signal),
  discard: (id: string, revision: number) =>
    sidecarRequest<void>("DELETE", `${path}/${encodeURIComponent(id)}?revision=${revision}`),
};
