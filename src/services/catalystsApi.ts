import { sidecarRequest } from "@/lib/sidecarClient";
import type { CatalystBatchResponse, CatalystSnapshot } from "@/types/catalysts";

export const catalystsApi = {
  get: (conid: number, symbol?: string) =>
    sidecarRequest<CatalystSnapshot>(
      "GET",
      `/engine/catalysts/${conid}${symbol ? `?symbol=${encodeURIComponent(symbol)}` : ""}`,
    ),
  batch: (items: { conid: number; symbol?: string }[]) =>
    sidecarRequest<CatalystBatchResponse>("POST", "/engine/catalysts/batch", { items }),
};
