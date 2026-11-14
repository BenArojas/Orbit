import { useEffect, useRef, useState } from "react";
import { useMutationState, useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { Bell } from "lucide-react";
import { CandlestickSeries, ColorType, createChart, HistogramSeries, LineSeries, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import DrawingsLayer from "@/components/charts/DrawingsLayer";
import { useDrawingsStore } from "@/store/drawings";
import { useDeleteDrawing, useDrawings } from "@/hooks/useDrawings";
import { useSettingsStore } from "@/store/settings";
import { PriceAlert } from "./Alerts";
import { errorText, ideasApi, valueText, type Candidate, type ChartEvidence } from "./api";

const indicators = { ema_21: "EMA 21", sma_50: "SMA 50", sma_200: "SMA 200", weekly_ema_8: "8-week EMA", weekly_ema_9: "9-week EMA" };
const colors = ["#4B83F2", "#B4500B", "#BA5293", "#0B9273", "#8F6FCD"];

function PriceChart({ data, name, active, timeframe }: { data: ChartEvidence; name: Candidate; active: string[]; timeframe: string }) {
  const host = useRef<HTMLDivElement>(null);
  const detachDrawings = useRef<(() => void) | null>(null);
  const [chart, setChart] = useState<{ api: IChartApi; candles: ISeriesApi<"Candlestick"> } | null>(null);
  const [visible, setVisible] = useState("");
  const theme = useSettingsStore((state) => state.themeMode);
  const tool = useDrawingsStore((state) => state.activeTool);
  const setTool = useDrawingsStore((state) => state.setActiveTool);
  const selected = useDrawingsStore((state) => state.selectedDrawingId);
  const hide = useDrawingsStore((state) => state.toggleDrawingsHidden);
  const hidden = useDrawingsStore((state) => state.drawingsHidden);
  const drawings = useDrawings(name.conid);
  const writes = useMutationState({ filters: { mutationKey: ["drawings", name.conid, "create"] }, select: (mutation) => mutation.state.status });
  const remove = useDeleteDrawing(name.conid);
  useEffect(() => { useDrawingsStore.getState().resetDrawingsForConidChange(); }, [name.conid]);
  useEffect(() => {
    const node = host.current;
    if (!node) return;
    const css = getComputedStyle(node);
    const api = createChart(node, { width: node.clientWidth, height: node.clientHeight,
      layout: { background: { type: ColorType.Solid, color: css.getPropertyValue("--card").trim() }, textColor: css.getPropertyValue("--ink2").trim(), fontFamily: "Geist Mono Variable, monospace", attributionLogo: false },
      grid: { vertLines: { visible: false }, horzLines: { color: css.getPropertyValue("--edge").trim() } },
      rightPriceScale: { minimumWidth: 70, borderVisible: false }, timeScale: { timeVisible: timeframe === "5min", borderVisible: false, rightOffset: 5 },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true }, handleScroll: { pressedMouseMove: true, mouseWheel: true, horzTouchDrag: true, vertTouchDrag: false },
    });
    const candles = api.addSeries(CandlestickSeries, { upColor: css.getPropertyValue("--up").trim(), downColor: css.getPropertyValue("--down").trim(), borderVisible: false,
      wickUpColor: css.getPropertyValue("--up").trim(), wickDownColor: css.getPropertyValue("--down").trim(), priceLineVisible: false });
    candles.setData(data.candles.map((bar) => ({ ...bar, time: bar.time as UTCTimestamp })));
    const volume = api.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, color: theme === "light" ? "#2459C455" : "#4B83F255", lastValueVisible: false, priceLineVisible: false }, 1);
    volume.setData(data.candles.map((bar) => ({ time: bar.time as UTCTimestamp, value: bar.volume })));
    api.panes()[1]?.setHeight(80);
    active.forEach((key) => {
      const points = data.series[key]?.points;
      if (!points?.length) return;
      const index = Object.keys(indicators).indexOf(key);
      const line = api.addSeries(LineSeries, { color: colors[index], lineWidth: 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false });
      line.setData(points.map((point) => ({ ...point, time: point.time as UTCTimestamp })));
    });
    api.timeScale().fitContent();
    api.timeScale().subscribeVisibleLogicalRangeChange((range) => { if (range) setVisible(`${range.from.toFixed(1)} to ${range.to.toFixed(1)}`); });
    const resize = new ResizeObserver(() => api.applyOptions({ width: node.clientWidth, height: node.clientHeight }));
    resize.observe(node); setChart({ api, candles });
    return () => { resize.disconnect(); detachDrawings.current?.(); api.remove(); };
  }, [data, theme, active, timeframe]);
  return <><div className="ideas-row drawing-tools" aria-label="Chart tools">
    {([null, "horizontal_line", "trend_line", "ray", "rectangle"] as const).map((id, i) => <Button key={id ?? "pointer"} aria-pressed={tool === id} onClick={() => setTool(tool === id ? null : id)}>{["Pointer", "Horizontal level", "Trend line", "Ray", "Rectangle"][i]}</Button>)}
    <Button onClick={hide} aria-pressed={hidden}>{hidden ? "Show drawings" : "Hide drawings"}</Button>
    <Button disabled={!selected || remove.isPending} onClick={() => { if (selected) remove.mutate(selected); }}>Delete selected drawing</Button>
    <Button onClick={() => chart?.api.timeScale().fitContent()}>Fit chart</Button></div>
    <p>Scroll to zoom. Drag to pan. Drag the lower edge to resize. {tool ? "Click the chart to place drawing anchors; Escape cancels." : "Select a tool to draw."}</p>
    <div className="ideas-chart-resize"><div className="ideas-chart-host" ref={host} aria-label={`${name.symbol} price chart`} />
      {chart && <DrawingsLayer chart={chart.api} series={chart.candles} containerRef={host} conid={name.conid} candles={data.candles} beforeChartRemove={detachDrawings} hidePriceLabels />}</div>
    <div className="chart-footnote"><output aria-label="Visible chart range">Visible bars: {visible}</output><span>Drawings: {drawings.data?.length ?? "unavailable"} · {timeframe} · completed bars</span></div>
    {writes[writes.length - 1] === "error" && <p role="alert">Drawing was not saved. Reconnect and try again.</p>}
    {!!drawings.data?.length && <details><summary>Drawing levels</summary><ul>{drawings.data.map((drawing) => <li key={drawing.id}>{drawing.kind.replace(/_/g, " ")}: {drawing.anchors.map((anchor) => valueText(anchor.price)).join(" → ")}</li>)}</ul></details>}
    {drawings.error && <p role="alert">Drawings unavailable: {errorText(drawings.error)}</p>}{remove.error && <p role="alert">{errorText(remove.error)}</p>}
  </>;
}

export default function IdeasChart({ name }: { name: Candidate }) {
  const [timeframe, setTimeframe] = useState("1d");
  const [active, setActive] = useState(["ema_21", "sma_200", "weekly_ema_8", "weekly_ema_9"]);
  const [alert, setAlert] = useState(false);
  const query = useQuery({ queryKey: ["ideas", "chart", name.conid, timeframe], queryFn: () => ideasApi.chart(name.conid, timeframe), retry: false });
  const data = query.data;
  return <section><div className="ideas-row"><h2>{name.symbol} chart</h2><label>Timeframe<select aria-label="Chart timeframe" value={timeframe} onChange={(e) => setTimeframe(e.target.value)}><option value="5min">5 minutes</option><option value="1d">Daily</option><option value="1w">Weekly</option></select></label>
    <Button onClick={() => setAlert(!alert)}><Bell size={16} />Price alert</Button><Button disabled={query.isFetching} onClick={() => void query.refetch()}>Refresh chart</Button></div>
    {alert && <PriceAlert name={name} initialPrice={data?.candles[data.candles.length - 1]?.close} close={() => setAlert(false)} />}
    <div className="ideas-row indicator-options">{Object.entries(indicators).map(([id, label], index) => <label key={id}><input type="checkbox" checked={active.includes(id)} onChange={(e) => setActive(e.target.checked ? [...active, id] : active.filter((k) => k !== id))} /><span className="indicator-swatch" style={{ background: colors[index] }} />{label}</label>)}</div>
    {query.error && <p role="alert">{errorText(query.error)}</p>}{query.isPending && <p role="status">Loading completed TWS bars and indicator warm-up history…</p>}
    {data && <>{!data.candles.length ? <p role="status">History unavailable for this timeframe. Connect Gateway or choose another timeframe.</p> : <PriceChart name={name} data={data} active={active} timeframe={timeframe} />}
      <div className="indicator-readings">{Object.entries(indicators).filter(([key]) => active.includes(key)).map(([key, label]) => {
        const series = data.series[key];
        return <p key={key}>{series?.points.length ? `${label}: ${valueText(series.points[series.points.length - 1]?.value)}` : series && series.has_bars >= series.needs_bars ? `${label} unavailable for this chart window. No aligned completed bars.` : `${label} needs ${series?.needs_bars ?? "more"} ${series?.unit ?? "bars"} of history; has ${series?.has_bars ?? 0}. Not drawn.`}</p>;
      })}</div>
      <p>Daily RSI 14: {valueText(data.indicators.rsi_14?.value)}. Daily ATR 14: {valueText(data.indicators.atr_14?.value)}. Session VWAP: {valueText(data.indicators.session_vwap?.value)}.</p>
      <p>Source: TWS, completed bars only. Weekly EMAs use real weekly closes. All-time-high coverage: {data.coverage.ath_status ?? "unknown"}. {data.coverage.reason}</p>
      {data.issues.map((issue) => <p key={issue} role="status">{issue}</p>)}</>}
  </section>;
}
