import { useLayoutEffect, useRef } from "react";
import { LineSeries, LineStyle, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import type { ChartSessionOverlays } from "@/types/chartPlanOverlay";

export function useVwapOverlay(
  api: IChartApi | null,
  overlays: ChartSessionOverlays | undefined,
  enabled: boolean,
  isDisposed?: () => boolean,
) {
  const vwapRef = useRef<ISeriesApi<"Line"> | null>(null);
  const vwapApiRef = useRef<IChartApi | null>(null);

  useLayoutEffect(() => {
    vwapRef.current = null;
    vwapApiRef.current = api;
    return () => { vwapRef.current = null; vwapApiRef.current = null; };
  }, [api]);

  useLayoutEffect(() => {
    if (!api || isDisposed?.()) return;
    if (vwapApiRef.current !== api) {
      vwapRef.current = null;
      vwapApiRef.current = api;
    }
    if (!vwapRef.current) {
      vwapRef.current = api.addSeries(LineSeries, {
        color: "#a855f7", lineWidth: 2, lineStyle: LineStyle.Dotted,
        lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
      });
    }
    const points = enabled && overlays?.vwap?.length
      ? overlays.vwap.map((point) => ({ time: point.time as UTCTimestamp, value: point.value }))
      : [];
    vwapRef.current.setData(points);
    vwapRef.current.applyOptions({ visible: enabled && points.length > 0 });
  }, [api, overlays, enabled, isDisposed]);
}
