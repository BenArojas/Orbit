import { sidecarRequest } from "@/lib/sidecarClient";
import type {
  ScannerHygieneFilters,
  ScannerPresetId,
  ScannerPresetMeta,
  ScannerRunResponse,
} from "@/types/marketScanner";

export const marketScannerApi = {
  presets: () => sidecarRequest<ScannerPresetMeta[]>("GET", "/scanner/presets"),
  run: (presetId: ScannerPresetId, filters: ScannerHygieneFilters, forceRefresh = false) =>
    sidecarRequest<ScannerRunResponse>("POST", "/scanner/run", {
      preset_id: presetId,
      filters,
      force_refresh: forceRefresh,
    }),
};
