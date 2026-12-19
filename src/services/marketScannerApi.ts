import { sidecarRequest } from "@/lib/sidecarClient";
import type {
  BoardRequest,
  BoardSnapshot,
  EvidenceBatch,
  EvidenceRequest,
  PriceBatch,
  ScannerHygieneFilters,
  ScannerPresetId,
  ScannerPresetMeta,
  ScannerRunResponse,
} from "@/types/marketScanner";

export const marketScannerApi = {
  presets: (signal?: AbortSignal) =>
    sidecarRequest<ScannerPresetMeta[]>("GET", "/scanner/presets", undefined, signal),
  board: (request: BoardRequest, signal?: AbortSignal) =>
    sidecarRequest<BoardSnapshot>("POST", "/scanner/board", request, signal),
  evidence: (request: EvidenceRequest, signal?: AbortSignal) =>
    sidecarRequest<EvidenceBatch>("POST", "/scanner/evidence", request, signal),
  prices: (conids: readonly number[], connectionId: string | null, signal?: AbortSignal) => {
    const params = new URLSearchParams({ conids: conids.join(",") });
    if (connectionId) params.set("connection_id", connectionId);
    return sidecarRequest<PriceBatch>(connectionId ? "POST" : "GET", `/scanner/prices?${params.toString()}`, undefined, signal);
  },
  run: (presetId: ScannerPresetId, filters: ScannerHygieneFilters, forceRefresh = false) =>
    sidecarRequest<ScannerRunResponse>("POST", "/scanner/run", {
      preset_id: presetId,
      filters,
      force_refresh: forceRefresh,
    }),
};
