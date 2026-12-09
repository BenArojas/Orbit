import { useLayoutEffect } from "react";
import { LineStyle, type IChartApi, type IPriceLine, type ISeriesApi } from "lightweight-charts";
import type { ChartSessionOverlays } from "@/types/chartPlanOverlay";
import { useVwapOverlay } from "./useVwapOverlay";

const LEVEL_SPECS: readonly { key: keyof Pick<ChartSessionOverlays, "pdh" | "pdl" | "pdc" | "pmh" | "pml">; label: string; color: string }[] = [
  { key: "pdh", label: "PDH", color: "#64758a" },
  { key: "pdl", label: "PDL", color: "#64758a" },
  { key: "pdc", label: "PDC", color: "#718198" },
  { key: "pmh", label: "PMH", color: "#986221" },
  { key: "pml", label: "PML", color: "#986221" },
];

export function useSessionOverlays(
  api: IChartApi | null,
  candles: ISeriesApi<"Candlestick"> | null,
  overlays: ChartSessionOverlays | undefined,
  enabled: boolean,
  isDisposed?: () => boolean,
) {
  useVwapOverlay(api, overlays, enabled, isDisposed);

  useLayoutEffect(() => {
    if (!api || !candles || isDisposed?.()) return;
    const priceLines: IPriceLine[] = [];
    if (enabled && overlays) {
      for (const spec of LEVEL_SPECS) {
        const val = overlays[spec.key];
        if (val == null) continue;
        priceLines.push(candles.createPriceLine({
          price: val, color: spec.color, lineWidth: 1, lineStyle: LineStyle.Dashed,
          axisLabelVisible: true, title: spec.label,
        }));
      }
    }
    return () => {
      if (isDisposed?.()) return;
      for (const line of priceLines) {
        try { candles.removePriceLine(line); } catch { /* disposed */ }
      }
    };
  }, [api, candles, overlays, enabled, isDisposed]);
}
