import { useEffect, useRef, useState, type ReactNode } from "react";
import { supportsChartStream, type ChartStreamBar } from "@/types/chartStream";
import { chartCandleLabel, chartTimeframeGroups, type ChartTimeframe } from "@/types/chartTimeframe";
import { chartIndicatorIds, indicators, type ChartIndicatorId } from "./chartIndicators";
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
import { errorText, ideasApi, ideasChartKey, valueText, type Candidate, type ChartEvidence } from "./api";

import { useLiveChart } from "./useLiveChart";

const EMPTY_LIVE_BARS: readonly ChartStreamBar[] = [];
const feedLabels = { connecting: "Connecting to updates…", updating: "Updating", closed: "Market closed", unavailable: "Updates unavailable" };


function ChartPlotLayout({ children, draftPanel }: { children: ReactNode; draftPanel?: ReactNode }) {
  return <div className="chart-plan-layout" data-drafting={!!draftPanel}>
    <div className="chart-plan-chart">{children}</div>
    {draftPanel}
  </div>;
}

function indicatorReading(series: ChartEvidence["series"][ChartIndicatorId] | undefined, hoverTime: number | null) {
  if (!series) return "—";
  const points = series.points;
  const point = hoverTime === null ? points[points.length - 1] : points.find(({ time }) => time === hoverTime);
  return point ? valueText(point.value) : "—";
}

function ChartLegend({ data, active, toggle, hoverTime }: {
  data?: ChartEvidence;
  active: readonly ChartIndicatorId[];
  toggle: (id: ChartIndicatorId) => void;
  hoverTime: number | null;
}) {
  return <div className="ideas-row indicator-options" role="group" aria-label="Moving averages">
    {chartIndicatorIds.map((id) => {
      const { label, color } = indicators[id];
      const series = data?.series[id];
      const selected = active.includes(id);
      return <div className="chart-indicator" key={id}>
        <Button type="button" aria-pressed={selected} aria-label={label} onClick={() => toggle(id)}>
          <span className="indicator-swatch" aria-hidden="true" style={{ background: color }} />{label}
        </Button>
        {selected && <span>{indicatorReading(series, hoverTime)}</span>}
      </div>;
    })}
  </div>;
}

function IndicatorCoverage({ data, active }: { data: ChartEvidence; active: readonly ChartIndicatorId[] }) {
  const short = active.filter((id) => data.series[id]?.has_bars < data.series[id]?.needs_bars);
  if (!short.length) return null;
  return <ul className="chart-indicator-coverage" aria-label="Indicator history">
    {short.map((id) => {
      const { needs_bars, has_bars, unit } = data.series[id];
      return <li key={id}>{indicators[id].label} needs {needs_bars} {unit}; {has_bars} available.</li>;
    })}
  </ul>;
}

function PriceChart({ data, name, active, toggle, timeframe, draftPanel, historyMessage, liveBars }: {
  data?: ChartEvidence; name: Candidate; active: readonly ChartIndicatorId[]; toggle: (id: ChartIndicatorId) => void; timeframe: string;
  draftPanel?: ReactNode; historyMessage: string | null; liveBars: readonly ChartStreamBar[];
}) {
  const host = useRef<HTMLDivElement>(null);
  const detachDrawings = useRef<(() => void) | null>(null);
  const theme = useSettingsStore((state) => state.themeMode);
  const tool = useDrawingsStore((state) => state.activeTool);
  const drawings = useDrawings(name.conid);
  const writes = useMutationState({ filters: { mutationKey: ["drawings", name.conid, "create"] }, select: (mutation) => mutation.state.status });
  const remove = useDeleteDrawing(name.conid);
  useEffect(() => { useDrawingsStore.getState().resetDrawingsForConidChange(); }, [name.conid]);
  const { chart, visible, hoverTime } = useIdeasPriceChart({ host, detachDrawings, data, theme, active, liveBars });
  const hasCandles = !!data && (data.candles.length > 0 || liveBars.length > 0);
  return <>
    <ChartLegend data={data} active={active} toggle={toggle} hoverTime={hoverTime} />
    {hasCandles && <>
      <ChartToolbar chart={chart?.api ?? null} remove={remove} />
      {tool && <p className="chart-drawing-hint" role="status">
        {tool === "horizontal_line" ? "Click a price to place the level." : "Click the start and end of the line."} Esc cancels.
      </p>}
    </>}
    <ChartPlotLayout draftPanel={draftPanel}>
      {hasCandles && data ? <>
        <div className="ideas-chart-resize"><div className="ideas-chart-host" ref={host} aria-label={`${name.symbol} price chart`} />
          {chart && <DrawingsLayer chart={chart.api} series={chart.candles} containerRef={host} conid={name.conid} candles={data.candles} beforeChartRemove={detachDrawings} hidePriceLabels persistAnchorEdits />}</div>
        <div className="chart-footnote"><output className="sr-only" aria-label="Visible chart range">Visible bars: {visible}</output><span>Drawings: {drawings.data?.length ?? "unavailable"} · {timeframe} · {liveBars.some((bar) => !bar.complete) ? "includes forming candle" : "completed bars"}</span><span role="status">{historyMessage}</span></div>
        {writes[writes.length - 1] === "error" && <p role="alert">Drawing was not saved. Reconnect and try again.</p>}
        {!!drawings.data?.length && <details><summary>Drawing levels</summary><ul>{drawings.data.map((drawing) => <li key={drawing.id}>{drawing.kind.replace(/_/g, " ")}: {drawing.anchors.map((anchor) => valueText(anchor.price)).join(" → ")}</li>)}</ul></details>}
        {drawings.error && <p role="alert">Drawings unavailable: {errorText(drawings.error)}</p>}{remove.error && <p role="alert">{errorText(remove.error)}</p>}
      </> : <p role="status">{historyMessage}</p>}
    </ChartPlotLayout>
  </>;
}

function chartHistoryMessage(data: ChartEvidence | undefined, timeframe: ChartTimeframe, error: Error | null, pending: boolean) {
  if (data?.candles.length && data.timeframe !== timeframe) {
    const shown = `showing ${chartCandleLabel(data.timeframe)} candles`;
    return pending ? `Loading ${chartCandleLabel(timeframe)} candles · ${shown}.`
      : `History unavailable for this timeframe · ${shown}.`;
  }
  if (data?.candles.length) return error ? "Latest history unavailable · showing last loaded candles." : null;
  if (error) return errorText(error);
  return pending ? "Loading completed TWS bars…"
    : "History unavailable for this timeframe. Connect Gateway or choose another timeframe.";
}

function useChartHistory(conid: number, timeframe: ChartTimeframe) {
  const client = useQueryClient();
  const queryKey = ideasChartKey(conid, timeframe);
  const [lastLoaded, setLastLoaded] = useState<{ conid: number; data: ChartEvidence }>();
  const query = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const latest = await ideasApi.chart(conid, timeframe, signal);
      if (!latest.candles.length && client.getQueryData<ChartEvidence>(queryKey)?.candles.length) {
        throw new Error("Latest chart history unavailable.");
      }
      return latest;
    },
    gcTime: Infinity,
    retry: false,
  });
  const current = query.data;
  useEffect(() => {
    if (current?.candles.length) setLastLoaded({ conid, data: current });
  }, [conid, current]);
  const displayed = current?.candles.length ? current : lastLoaded?.conid === conid ? lastLoaded.data : current;
  return { query, displayed };
}

export default function IdeasChart({ name, draftPanel }: { name: Candidate; draftPanel?: ReactNode }) {
  const [timeframe, setTimeframe] = useState<ChartTimeframe>("1d");
  const [active, setActive] = useState<readonly ChartIndicatorId[]>(chartIndicatorIds);
  const toggle = (id: ChartIndicatorId) => setActive((current) =>
    current.includes(id) ? current.filter((selected) => selected !== id) : [...current, id]);
  const [alert, setAlert] = useState(false);
  const history = useChartHistory(name.conid, timeframe);
  const { query } = history;
  const live = useLiveChart(name.conid, timeframe);
  const data = live.bars.length && query.data ? query.data : history.displayed;
  const liveBars = data?.timeframe === timeframe ? live.bars : EMPTY_LIVE_BARS;
  const historyMessage = liveBars.length && !data?.candles.length
    ? null : chartHistoryMessage(data, timeframe, query.error, query.isFetching || query.isPending);
  return <section><div className="ideas-row"><h2>{name.symbol} chart</h2><label>Timeframe<select aria-label="Chart timeframe" value={timeframe} onChange={(event) => setTimeframe(event.target.value as ChartTimeframe)}>
      {chartTimeframeGroups.map(({ label, items }) => <optgroup key={label} label={label}>
        {items.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
      </optgroup>)}
    </select></label>
    {supportsChartStream(timeframe) && <span role="status">{feedLabels[live.state]}</span>}
    <Button onClick={() => setAlert(!alert)}><Bell size={16} />Price alert</Button><Button disabled={query.isFetching} onClick={() => void query.refetch()}>Refresh chart</Button></div>
    {alert && <PriceAlert name={name} initialPrice={data?.candles[data.candles.length - 1]?.close} close={() => setAlert(false)} />}
    <PriceChart name={name} data={data} active={active} toggle={toggle} timeframe={data?.timeframe ?? timeframe} draftPanel={draftPanel}
      historyMessage={historyMessage} liveBars={liveBars} />
    {query.data && <>
      <IndicatorCoverage data={query.data} active={active} />
      {query.data.issues.map((issue) => <p key={issue} role="status">{issue}</p>)}</>}
  </section>;
}
