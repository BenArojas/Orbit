import { useEffect, useRef } from "react";
import { LineSeries, LineStyle, type IChartApi, type IPriceLine, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import type { ChartSessionOverlays } from "@/types/chartPlanOverlay";

const LEVEL_SPECS: readonly { key: keyof Pick<ChartSessionOverlays, "pdh" | "pdl" | "pdc" | "pmh" | "pml">; label: string; color: string }[] = [
  { key: "pdh", label: "Prior Day High (PDH)", color: "#0ea5e9" },
  { key: "pdl", label: "Prior Day Low (PDL)", color: "#0ea5e9" },
  { key: "pdc", label: "Prior Day Close (PDC)", color: "#94a3b8" },
  { key: "pmh", label: "Premarket High (PMH)", color: "#f59e0b" },
  { key: "pml", label: "Premarket Low (PML)", color: "#f59e0b" },
];

export function useSessionOverlays(
  api: IChartApi | null,
  candles: ISeriesApi<"Candlestick"> | null,
  overlays: ChartSessionOverlays | undefined,
  enabled: boolean,
) {
  const vwapRef = useRef<ISeriesApi<"Line"> | null>(null);

  useEffect(() => {
    if (!api || !candles) return;
    const priceLines: IPriceLine[] = [];
    if (enabled && overlays) {
      for (const spec of LEVEL_SPECS) {
        const val = overlays[spec.key];
        if (val == null) continue;
        priceLines.push(candles.createPriceLine({
          price: val,
          color: spec.color,
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: spec.label,
        }));
      }
    }
    return () => {
      for (const line of priceLines) {
        try { candles.removePriceLine(line); } catch { /* chart already disposed */ }
      }
    };
  }, [api, candles, overlays, enabled]);

  useEffect(() => {
    if (!api) return;
    if (!vwapRef.current) {
      vwapRef.current = api.addSeries(LineSeries, {
        color: "#a855f7",
        lineWidth: 2,
        lineStyle: LineStyle.Dotted,
        lastValueVisible: false,
        priceLineVisible: false,
        crosshairMarkerVisible: false,
      });
    }
    const pts = enabled && overlays?.vwap?.length
      ? overlays.vwap.map((p) => ({ time: p.time as UTCTimestamp, value: p.value }))
      : [];
    vwapRef.current.setData(pts);
    vwapRef.current.applyOptions({ visible: enabled && pts.length > 0 });
  }, [api, overlays, enabled]);
}
