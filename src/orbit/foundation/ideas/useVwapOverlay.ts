import { useLayoutEffect, useMemo, useRef } from "react";
import { LineSeries, LineStyle, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import type { CandleData } from "@/modules/parallax/api";
import type { ChartSessionOverlays } from "@/types/chartPlanOverlay";

type VwapPoint = { time: UTCTimestamp; value: number };
type VwapSeries = { api: IChartApi; series: ISeriesApi<"Line">; points: VwapPoint[] };
const NO_POINTS: VwapPoint[] = [];

function plottedPoints(candles: readonly CandleData[] | undefined, values: ChartSessionOverlays["vwap"] | undefined) {
  if (!candles?.length || !values?.length) return NO_POINTS;
  const byTime = new Map(values.filter(({ value }) => Number.isFinite(value)).map(({ time, value }) => [time, value]));
  return candles.flatMap(({ time }) => {
    const value = byTime.get(time);
    return value === undefined ? [] : [{ time: time as UTCTimestamp, value }];
  });
}

function samePoints(left: VwapPoint[], right: VwapPoint[]) {
  return left === right || (left.length === right.length && left.every((point, index) =>
    point.time === right[index].time && point.value === right[index].value));
}

export function useVwapOverlay(
  api: IChartApi | null,
  candles: readonly CandleData[] | undefined,
  values: ChartSessionOverlays["vwap"] | undefined,
  enabled: boolean,
  isDisposed?: () => boolean,
) {
  const vwapRef = useRef<VwapSeries | null>(null);
  const points = useMemo(() => plottedPoints(candles, values), [candles, values]);

  useLayoutEffect(() => {
    if (!api || isDisposed?.()) return;
    const desired = enabled ? points : NO_POINTS;
    const current = vwapRef.current?.api === api ? vwapRef.current : null;
    if (!current && !desired.length) return;
    if (current && samePoints(current.points, desired)) return;
    const series = current?.series ?? api.addSeries(LineSeries, {
        color: "#a855f7", lineWidth: 2, lineStyle: LineStyle.Dotted,
        lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
    });
    series.setData(desired);
    vwapRef.current = { api, series, points: desired };
  }, [api, points, enabled, isDisposed]);
}
