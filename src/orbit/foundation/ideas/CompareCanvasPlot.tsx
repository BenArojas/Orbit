import { useLayoutEffect, useRef } from "react";
import { ColorType, CrosshairMode, LineSeries, LineStyle, createChart, type BusinessDay, type IChartApi, type ISeriesApi, type SeriesType } from "lightweight-charts";
import { useSettingsStore } from "@/store/settings";

export interface CanvasLineSeries {
  label: string;
  color: string;
  points: readonly { date: string; value: number }[];
}

function toBusinessDay(iso: string): BusinessDay {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return { year: y, month: m, day: d };
}

function resolveColor(token: string, style: CSSStyleDeclaration): string {
  const match = token.match(/^var\((--[^)]+)\)$/);
  return match ? (style.getPropertyValue(match[1]).trim() || "#2459C4") : token;
}

function buildChart(node: HTMLDivElement, height: number, unit: "%" | "ratio"): IChartApi {
  return createChart(node, {
    width: node.clientWidth,
    height,
    layout: { attributionLogo: false, fontFamily: "Geist Mono Variable, monospace", fontSize: 11 },
    crosshair: { mode: CrosshairMode.Normal },
    rightPriceScale: { borderVisible: false, minimumWidth: 62 },
    leftPriceScale: { visible: false },
    grid: { vertLines: { visible: false } },
    timeScale: { borderVisible: false, fixLeftEdge: true, fixRightEdge: true },
    localization: {
      priceFormatter: (v: number) => (unit === "%" ? `${v >= 0 ? "+" : ""}${v.toFixed(1)}%` : v.toFixed(3)),
    },
  });
}

function applySeriesData(
  api: IChartApi,
  node: HTMLDivElement,
  series: readonly CanvasLineSeries[],
  zeroLine: boolean,
): ISeriesApi<SeriesType>[] {
  const style = getComputedStyle(node);
  api.applyOptions({
    layout: { background: { type: ColorType.Solid, color: style.getPropertyValue("--card").trim() }, textColor: style.getPropertyValue("--ink2").trim() },
    grid: { horzLines: { color: style.getPropertyValue("--edge").trim() } },
  });
  const created: ISeriesApi<SeriesType>[] = [];
  for (const item of series) {
    if (!item.points.length) continue;
    const line = api.addSeries(LineSeries, {
      color: resolveColor(item.color, style),
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: true,
    });
    line.setData(item.points.map((p) => ({ time: toBusinessDay(p.date), value: p.value })));
    created.push(line);
  }
  if (zeroLine && created[0]) {
    created[0].createPriceLine({
      price: 0,
      color: style.getPropertyValue("--ink3").trim() || "#888",
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: false,
    });
  }
  api.timeScale().fitContent();
  return created;
}

export function CompareCanvasPlot({ title, series, height, unit = "%", zeroLine = false }: {
  title: string;
  series: readonly CanvasLineSeries[];
  height: number;
  unit?: "%" | "ratio";
  zeroLine?: boolean;
}) {
  const host = useRef<HTMLDivElement>(null);
  const theme = useSettingsStore((state) => state.themeMode);
  const hasPoints = series.some((s) => s.points.length > 0);

  useLayoutEffect(() => {
    const node = host.current;
    if (!node || !hasPoints) return;
    const api = buildChart(node, height, unit);
    applySeriesData(api, node, series, zeroLine);
    const resize = new ResizeObserver(() => api.resize(node.clientWidth, height));
    resize.observe(node);
    return () => { resize.disconnect(); api.remove(); };
  }, [series, height, unit, zeroLine, theme, hasPoints]);

  if (!hasPoints) return <p className="compare-empty">{title} unavailable.</p>;
  return <figure className="compare-plot">
    <div className="compare-plot-head">
      <figcaption>{title}</figcaption>
      <div className="compare-plot-legend">
        {series.map((s) => (
          <span key={s.label}><i style={{ background: s.color }} aria-hidden="true" />{s.label}</span>
        ))}
      </div>
    </div>
    <div ref={host} className="compare-canvas-host" style={{ height }} role="img" aria-label={title} />
  </figure>;
}
