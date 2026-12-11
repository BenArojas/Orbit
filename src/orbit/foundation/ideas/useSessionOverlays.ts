import { useLayoutEffect } from "react";
import { LineStyle, type IChartApi, type IPriceLine, type ISeriesApi } from "lightweight-charts";
import type { CandleData } from "@/modules/parallax/api";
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
  bars: readonly CandleData[] | undefined,
  overlays: ChartSessionOverlays | undefined,
  enabled: boolean,
  isDisposed?: () => boolean,
) {
  const { pdh, pdl, pdc, pmh, pml } = overlays ?? {};
  useVwapOverlay(api, bars, overlays?.vwap, enabled, isDisposed);

  useLayoutEffect(() => {
    if (!api || !candles || !enabled || isDisposed?.()) return;
    const priceLines: IPriceLine[] = [];
    const levels = { pdh, pdl, pdc, pmh, pml };
    for (const spec of LEVEL_SPECS) {
      const val = levels[spec.key];
      if (val == null || !Number.isFinite(val)) continue;
      priceLines.push(candles.createPriceLine({
        price: val, color: spec.color, lineWidth: 1, lineStyle: LineStyle.Dashed,
        axisLabelVisible: true, title: spec.label,
      }));
    }
    return () => {
      if (isDisposed?.()) return;
      for (const line of priceLines) {
        try { candles.removePriceLine(line); } catch { /* disposed */ }
      }
    };
  }, [api, candles, pdh, pdl, pdc, pmh, pml, enabled, isDisposed]);
}
