import { useEffect, useRef, useState, type ReactNode } from "react";
import { colors, indicators } from "./chartIndicators";
import { useIdeasPriceChart } from "./useIdeasPriceChart";
import { ChartToolbar } from "./ChartToolbar";
import { useMutationState, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { Bell } from "lucide-react";
import DrawingsLayer from "@/components/charts/DrawingsLayer";
import { useDrawingsStore } from "@/store/drawings";
import { useDeleteDrawing, useDrawings } from "@/hooks/useDrawings";
import { useSettingsStore } from "@/store/settings";
import { PriceAlert } from "./Alerts";
import { errorText, ideasApi, valueText, type Candidate, type ChartEvidence } from "./api";


function ChartPlotLayout({ children, draftPanel }: { children: ReactNode; draftPanel?: ReactNode }) {
  return <div className="chart-plan-layout" data-drafting={!!draftPanel}>
    <div className="chart-plan-chart">{children}</div>
    {draftPanel}
  </div>;
}

function PriceChart({ data, name, active, timeframe, draftPanel, historyMessage }: {
  data?: ChartEvidence; name: Candidate; active: string[]; timeframe: string;
  draftPanel?: ReactNode; historyMessage: string | null;
}) {
  const host = useRef<HTMLDivElement>(null);
  const detachDrawings = useRef<(() => void) | null>(null);
  const theme = useSettingsStore((state) => state.themeMode);
  const tool = useDrawingsStore((state) => state.activeTool);
  const drawings = useDrawings(name.conid);
  const writes = useMutationState({ filters: { mutationKey: ["drawings", name.conid, "create"] }, select: (mutation) => mutation.state.status });
  const remove = useDeleteDrawing(name.conid);
  useEffect(() => { useDrawingsStore.getState().resetDrawingsForConidChange(); }, [name.conid]);
  const { chart, visible } = useIdeasPriceChart({ host, detachDrawings, data, theme, active, timeframe });
  const hasCandles = !!data?.candles.length;
  return <>
    {hasCandles && <>
      {historyMessage && <p role="status">{historyMessage}</p>}
      <ChartToolbar chart={chart?.api ?? null} remove={remove} />
      <p>Scroll to zoom. Drag to pan. Drag the lower edge to resize. {tool ? "Click the chart to place drawing anchors; Escape cancels." : "Select a tool to draw."}</p>
    </>}
    <ChartPlotLayout draftPanel={draftPanel}>
      {hasCandles && data ? <>
        <div className="ideas-chart-resize"><div className="ideas-chart-host" ref={host} aria-label={`${name.symbol} price chart`} />
          {chart && <DrawingsLayer chart={chart.api} series={chart.candles} containerRef={host} conid={name.conid} candles={data.candles} beforeChartRemove={detachDrawings} hidePriceLabels />}</div>
        <div className="chart-footnote"><output aria-label="Visible chart range">Visible bars: {visible}</output><span>Drawings: {drawings.data?.length ?? "unavailable"} · {timeframe} · completed bars</span></div>
        {writes[writes.length - 1] === "error" && <p role="alert">Drawing was not saved. Reconnect and try again.</p>}
        {!!drawings.data?.length && <details><summary>Drawing levels</summary><ul>{drawings.data.map((drawing) => <li key={drawing.id}>{drawing.kind.replace(/_/g, " ")}: {drawing.anchors.map((anchor) => valueText(anchor.price)).join(" → ")}</li>)}</ul></details>}
        {drawings.error && <p role="alert">Drawings unavailable: {errorText(drawings.error)}</p>}{remove.error && <p role="alert">{errorText(remove.error)}</p>}
      </> : <p role="status">{historyMessage}</p>}
    </ChartPlotLayout>
  </>;
}

function chartHistoryMessage(data: ChartEvidence | undefined, error: unknown, pending: boolean) {
  if (data?.candles.length) return error ? "Latest history unavailable · showing last loaded candles." : null;
  if (error) return errorText(error);
  return pending ? "Loading completed TWS bars and indicator warm-up history…"
    : "History unavailable for this timeframe. Connect Gateway or choose another timeframe.";
}

export default function IdeasChart({ name, draftPanel }: { name: Candidate; draftPanel?: ReactNode }) {
  const [timeframe, setTimeframe] = useState("1d");
  const [active, setActive] = useState(["ema_21", "sma_200", "weekly_ema_8", "weekly_ema_9"]);
  const [alert, setAlert] = useState(false);
  const client = useQueryClient();
  const chartKey = ["ideas", "chart", name.conid, timeframe];
  const query = useQuery({
    queryKey: chartKey,
    queryFn: async () => {
      const latest = await ideasApi.chart(name.conid, timeframe);
      if (!latest.candles.length && client.getQueryData<ChartEvidence>(chartKey)?.candles.length) {
        throw new Error("Latest chart history unavailable.");
      }
      return latest;
    },
    gcTime: Infinity,
    retry: false,
  });
  const data = query.data;
  return <section><div className="ideas-row"><h2>{name.symbol} chart</h2><label>Timeframe<select aria-label="Chart timeframe" value={timeframe} onChange={(e) => setTimeframe(e.target.value)}><option value="5min">5 minutes</option><option value="1d">Daily</option><option value="1w">Weekly</option></select></label>
    <Button onClick={() => setAlert(!alert)}><Bell size={16} />Price alert</Button><Button disabled={query.isFetching} onClick={() => void query.refetch()}>Refresh chart</Button></div>
    {alert && <PriceAlert name={name} initialPrice={data?.candles[data.candles.length - 1]?.close} close={() => setAlert(false)} />}
    <div className="ideas-row indicator-options">{Object.entries(indicators).map(([id, label], index) => <label key={id}><input type="checkbox" checked={active.includes(id)} onChange={(e) => setActive(e.target.checked ? [...active, id] : active.filter((k) => k !== id))} /><span className="indicator-swatch" style={{ background: colors[index] }} />{label}</label>)}</div>
    <PriceChart name={name} data={data} active={active} timeframe={timeframe} draftPanel={draftPanel}
      historyMessage={chartHistoryMessage(data, query.error, query.isPending)} />
    {data && <>
      <div className="indicator-readings">{Object.entries(indicators).filter(([key]) => active.includes(key)).map(([key, label]) => {
        const series = data.series[key];
        return <p key={key}>{series?.points.length ? `${label}: ${valueText(series.points[series.points.length - 1]?.value)}` : series && series.has_bars >= series.needs_bars ? `${label} unavailable for this chart window. No aligned completed bars.` : `${label} needs ${series?.needs_bars ?? "more"} ${series?.unit ?? "bars"} of history; has ${series?.has_bars ?? 0}. Not drawn.`}</p>;
      })}</div>
      <p>Daily RSI 14: {valueText(data.indicators.rsi_14?.value)}. Daily ATR 14: {valueText(data.indicators.atr_14?.value)}. Session VWAP: {valueText(data.indicators.session_vwap?.value)}.</p>
      <p>Source: TWS, completed bars only. Weekly EMAs use real weekly closes. All-time-high coverage: {data.coverage.ath_status ?? "unknown"}. {data.coverage.reason}</p>
      {data.issues.map((issue) => <p key={issue} role="status">{issue}</p>)}</>}
  </section>;
}
