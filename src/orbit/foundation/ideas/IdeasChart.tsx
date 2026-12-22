import { useEffect, useRef, useState, type ReactNode } from "react";
import { Bell } from "lucide-react";
import { supportsChartStream, type ChartFeedState, type ChartStreamBar } from "@/types/chartStream";
import { usePaperBrokerStatus } from "@/hooks/usePaperBrokerConnection";
import { Picker } from "../components/Picker";
import { chartCandleLabel, chartTimeframeGroups, isIntradayTimeframe, type ChartTimeframe } from "@/types/chartTimeframe";
import { chartIndicatorIds, indicators, type ChartIndicatorId } from "./chartIndicators";
import { useIdeasPriceChart } from "./useIdeasPriceChart";
import { ChartToolbar } from "./ChartToolbar";
import { useMutationState, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import DrawingsLayer from "@/components/charts/DrawingsLayer";
import { useDrawingsStore } from "@/store/drawings";
import { useDeleteDrawing, useDrawings } from "@/hooks/useDrawings";
import { useSettingsStore } from "@/store/settings";
import { ChartUnavailable, type ChartUnavailableReason } from "./ChartUnavailable";
import type { PrepareChartAlert, RegisterChartAlert } from "@/types/chartAlertPreparation";
import type { SetupReviewSelection } from "@/types/agentReview";
import { useWorkspaceReview } from "../agent/useAgentReviewWorkspace";
import type { ChartPlanLevelDraft } from "@/types/chartPlanOverlay";
import { useFoundationPreferences } from "../preferences";
import { ChartPlanLevelsLayer } from "./ChartPlanLevelsLayer";
import { ChartPriceAlert } from "./ChartPriceAlert";
import { MicrostructureCard } from "./MicrostructureCard";
import { errorText, ideasApi, ideasChartKey, valueText, type Candidate, type ChartEvidence } from "./api";
import { useLiveChart } from "./useLiveChart";
import { useSessionOverlays } from "./useSessionOverlays";
import { PriceChartBoundary } from "./PriceChartBoundary";
import { defaultChartRange, isSessionOverlayWindow, timeframeForChartRange, type ChartRange, type ChartViewportPreset } from "./chartRange";
import { easternMarketDate } from "./marketIndexReading";
import type { IdeasConnection } from "./useIdeasMarket";

const EMPTY_LIVE_BARS: readonly ChartStreamBar[] = [];
const feedLabels = { connecting: "Connecting…", updating: "Updating", closed: "Market closed", unavailable: "Updates unavailable" };
const chartDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" });
const chartClock = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short", timeZone: "America/New_York" });
const dollarMove = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", signDisplay: "exceptZero" });
const percentMove = new Intl.NumberFormat("en-US", { style: "percent", signDisplay: "exceptZero", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const chartRanges: readonly [ChartRange, string, string][] = [
  ["1d", "1D", "1 day"], ["5d", "5D", "5 trading days"], ["1m", "1M", "1 month"],
  ["3m", "3M", "3 months"], ["1y", "1Y", "1 year"], ["all", "All", "All available history"],
];

function ChartReading({ data, bars, state, retry }: {
  data?: ChartEvidence; bars: readonly ChartStreamBar[]; state?: ChartFeedState; retry?: () => void;
}) {
  const completed = data?.candles[data.candles.length - 1];
  const streamed = bars[bars.length - 1];
  const latest = streamed && (!completed || streamed.candle.time >= completed.time) ? streamed.candle : completed;
  const intraday = data && isIntradayTimeframe(data.timeframe);
  const date = latest && new Date(latest.time * 1000);
  const priorClose = data?.overlays?.pdc;
  const sessionDate = latest && (intraday ? easternMarketDate(latest.time) : date?.toISOString().slice(0, 10));
  const move = latest && priorClose && priorClose > 0 && sessionDate === easternMarketDate(Date.now() / 1000)
    ? latest.close - priorClose : null;
  return <div className="chart-reading">
    {state === "connecting" && latest === completed && completed && <span>Last completed bar</span>}
    {latest && date && <><strong>${valueText(latest.close)}</strong>
      {move !== null && priorClose && <span className="chart-daily-move" data-direction={move > 0 ? "up" : move < 0 ? "down" : "flat"}>
        {dollarMove.format(move)} ({percentMove.format(move / priorClose)})
      </span>}
      <time dateTime={date.toISOString()}>
      {intraday ? chartClock.format(date) + " ET" : chartDate.format(date)}
    </time></>}
    {state && <span className="chart-feed-state" data-state={state} role="status">{feedLabels[state]}</span>}
    {retry && <Button type="button" onClick={retry}>Retry chart updates</Button>}
  </div>;
}

function ChartPlotLayout({ children, draftPanel }: { children: ReactNode; draftPanel?: ReactNode }) {
  return <div className="chart-plan-layout price-chart-layout" data-drafting={!!draftPanel}>
    <div className="chart-plan-chart">{children}</div>
    {draftPanel}
  </div>;
}

function ChartRangePicker({ range, choose }: { range: ChartRange; choose: (range: ChartRange) => void }) {
  return <div className="chart-range" role="group" aria-label="Chart range">
    <span aria-hidden="true">Range</span>
    {chartRanges.map(([id, label, description]) => <Button key={id} type="button" aria-label={description}
      aria-pressed={range === id} onClick={() => choose(id)}>{label}</Button>)}
  </div>;
}

function EmptyChartSurface({ symbol, preset, saveRange, reason, onRetry }: {
  symbol: string; preset: ChartViewportPreset; saveRange: (range: ChartRange) => void;
  reason: ChartUnavailableReason; onRetry?: () => void;
}) {
  return <div className="price-chart-surface">
    <div className="price-chart-toolbar">
      <ChartRangePicker range={preset.range} choose={saveRange} />
      <span className="chart-placeholder-frame">{symbol} · {chartCandleLabel(preset.timeframe)} candles</span>
    </div>
    <div className="price-chart-legend" aria-hidden="true" />
    <ChartUnavailable symbol={symbol} timeframe={preset.timeframe} reason={reason} onRetry={onRetry} />
    <div className="chart-footnote" aria-hidden="true" />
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

function PriceChartControls({ range, saveRange, remove, data, active, toggle, hoverTime, sessionLevels }: {
  range: ChartRange; saveRange: (range: ChartRange) => void;
  remove: ReturnType<typeof useDeleteDrawing>; data: ChartEvidence; active: readonly ChartIndicatorId[];
  toggle: (id: ChartIndicatorId) => void; hoverTime: number | null; sessionLevels: boolean;
}) {
  const priorLevels = [data.overlays?.pdh, data.overlays?.pdc, data.overlays?.pdl].some((level) => level != null);
  return <>
    <div className="price-chart-toolbar"><ChartRangePicker range={range} choose={saveRange} />
      <ChartToolbar onFit={() => saveRange("all")} remove={remove} /></div>
    <div className="price-chart-legend">
      <ChartLegend data={data} active={active} toggle={toggle} hoverTime={hoverTime} />
      {sessionLevels && priorLevels && <span className="chart-prior-day-label">Prior day · High / Close / Low</span>}
    </div>
  </>;
}

function PriceChart({ data, name, active, toggle, preset, saveRange, planLevels, showOverlays, historyMessage, liveBars, empty }: {
  data?: ChartEvidence; name: Candidate; active: readonly ChartIndicatorId[]; toggle: (id: ChartIndicatorId) => void;
  preset: ChartViewportPreset; saveRange: (range: ChartRange) => void;
  empty?: ReactNode; planLevels?: ChartPlanLevelDraft; showOverlays: boolean;
  historyMessage: string | null; liveBars: readonly ChartStreamBar[];
}) {
  const host = useRef<HTMLDivElement>(null);
  const detachDrawings = useRef<(() => void) | null>(null);
  const theme = useSettingsStore((state) => state.themeMode);
  const tool = useDrawingsStore((state) => state.activeTool);
  const drawings = useDrawings(name.conid);
  const writes = useMutationState({ filters: { mutationKey: ["drawings", name.conid, "create"] }, select: (mutation) => mutation.state.status });
  const remove = useDeleteDrawing(name.conid);
  useEffect(() => { useDrawingsStore.getState().resetDrawingsForConidChange(); }, [name.conid]);
  const { chart, visible, hoverTime, visibleSeconds } = useIdeasPriceChart({ host, detachDrawings, data, theme, active, liveBars, preset });
  const timeframe = data?.timeframe ?? preset.timeframe;
  const sessionLevels = showOverlays && isSessionOverlayWindow(timeframe, visibleSeconds);
  useSessionOverlays(chart?.api ?? null, chart?.candles ?? null, data?.candles, data?.overlays, sessionLevels, chart?.isDisposed);
  if (!data || (data.candles.length === 0 && liveBars.length === 0)) return <>{empty}</>;
  return <><div className="price-chart-surface">
        <PriceChartControls range={preset.range} saveRange={saveRange} remove={remove}
          data={data} active={active} toggle={toggle} hoverTime={hoverTime} sessionLevels={sessionLevels} />
        {tool && <p className="chart-drawing-hint" role="status">
          {tool === "horizontal_line" ? "Click a price to place the level." : "Click the start and end of the line."} Esc cancels.
        </p>}
        <div className="ideas-chart-resize"><div className="ideas-chart-host" ref={host} aria-label={`${name.symbol} price chart`} />
          {chart && <DrawingsLayer chart={chart.api} series={chart.candles} containerRef={host} conid={name.conid} candles={data.candles} beforeChartRemove={detachDrawings} hidePriceLabels persistAnchorEdits />}</div>
        <ChartPlanLevelsLayer series={chart?.candles ?? null} containerRef={host} plan={planLevels}
          atr14={data.overlays?.atr_14 ?? null} isDisposed={chart?.isDisposed} visibleRange={visible} />
        <div className="chart-footnote"><output className="sr-only" aria-label="Visible chart range">Visible bars: {visible}</output><span>Drawings: {drawings.data?.length ?? "unavailable"} · {chartCandleLabel(timeframe)} candles · {liveBars.some((bar) => !bar.complete) ? "includes forming candle" : "completed bars"}</span><span role="status">{historyMessage}</span></div>
        </div>
        {writes[writes.length - 1] === "error" && <p role="alert">Drawing was not saved. Reconnect and try again.</p>}
        {!!drawings.data?.length && <details><summary>Drawing levels</summary><ul>{drawings.data.map((drawing) => <li key={drawing.id}>{drawing.kind.replace(/_/g, " ")}: {drawing.anchors.map((anchor) => valueText(anchor.price)).join(" → ")}</li>)}</ul></details>}
        {drawings.error && <p role="alert">Drawings unavailable: {errorText(drawings.error)}</p>}{remove.error && <p role="alert">{errorText(remove.error)}</p>}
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

function useChartHistory(conid: number, timeframe: ChartTimeframe, includeExtended: boolean) {
  const client = useQueryClient();
  const { sidecar, status } = usePaperBrokerStatus();
  const connected = status.data?.connected;
  const connection: IdeasConnection = sidecar.status === "error" || status.isError ? "unavailable"
    : connected === undefined ? "checking" : connected ? "connected" : "disconnected";
  const historical = !supportsChartStream(timeframe);
  const priorConnection = useRef(connection);
  const queryKey = ideasChartKey(conid, timeframe, includeExtended);
  const [lastLoaded, setLastLoaded] = useState<{ conid: number; data: ChartEvidence }>();
  const query = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const latest = await ideasApi.chart(conid, timeframe, signal, includeExtended);
      if (!latest.candles.length && client.getQueryData<ChartEvidence>(queryKey)?.candles.length) {
        throw new Error("Latest chart history unavailable.");
      }
      return latest;
    },
    gcTime: Infinity,
    retry: false,
    refetchInterval: ({ state }) => connected !== false && (historical || state.data?.chart_ref) ? 300_000 : false,
  });
  useEffect(() => {
    if (connection === "connected" && (priorConnection.current === "disconnected" || priorConnection.current === "unavailable")) void client.invalidateQueries({ queryKey: ideasChartKey(conid, timeframe, includeExtended) });
    priorConnection.current = connection;
  }, [client, conid, connection, timeframe, includeExtended]);
  const current = query.data;
  useEffect(() => {
    if (current?.candles.length) setLastLoaded({ conid, data: current });
  }, [conid, current]);
  const displayed = current?.candles.length ? current : lastLoaded?.conid === conid ? lastLoaded.data : current;
  const connectionId = connected ? (status.data?.connection_id ?? null) : null;
  return { query, displayed, connection, connectionId };
}

export default function IdeasChart({ name, draftPanel, draftAction, planLevels, setupContext }: {
  name: Candidate; draftPanel?: ReactNode; draftAction?: ReactNode; planLevels?: ChartPlanLevelDraft;
  setupContext?: SetupReviewSelection;
}) {
  const [preset, setPreset] = useState<ChartViewportPreset>({ timeframe: "1d", range: "3m" });
  const { timeframe } = preset;
  const [active, setActive] = useState<readonly ChartIndicatorId[]>(chartIndicatorIds);
  const [showOverlays, setShowOverlays] = useState(true);
  const showExtendedHours = useFoundationPreferences((s) => s.showExtendedHours);
  const setPrefs = useFoundationPreferences((s) => s.set);
  const toggle = (id: ChartIndicatorId) => setActive((current) =>
    current.includes(id) ? current.filter((selected) => selected !== id) : [...current, id]);
  const history = useChartHistory(name.conid, timeframe, showExtendedHours);
  const { query } = history;
  const live = useLiveChart(name.conid, timeframe);
  const data = live.bars.length && query.data ? query.data : history.displayed;
  const liveBars = data?.timeframe === timeframe ? live.bars : EMPTY_LIVE_BARS;
  const historyMessage = liveBars.length && !data?.candles.length
    ? null : chartHistoryMessage(data, timeframe, query.error, query.isFetching || query.isPending);
  const retryChart = () => {
    if (live.state === "unavailable") live.retry();
    return query.refetch();
  };
  const retry = !query.isFetching && (live.state === "unavailable" || query.isError || (!query.data?.candles.length && !liveBars.length))
    ? retryChart : undefined;
  return <ChartWorkspace name={name} preset={preset} setPreset={setPreset} active={active} toggle={toggle}
    showOverlays={showOverlays} setShowOverlays={setShowOverlays}
    showExtendedHours={showExtendedHours} onToggleExtended={() => setPrefs({ showExtendedHours: !showExtendedHours })}
    draftPanel={draftPanel} draftAction={draftAction} planLevels={planLevels} data={data} liveBars={liveBars}
    feed={live.state} setupContext={setupContext} history={history} historyMessage={historyMessage} retry={retry} retryChart={retryChart} />;
}

function ChartTopBar({ name, timeframe, setTimeframe, showOverlays, setShowOverlays,
  showExtendedHours, onToggleExtended, draftAction, onReview, registerAlert, data, liveBars, feed, chartReady, offline, hasCandles, retry }: {
  name: Candidate; timeframe: ChartTimeframe; setTimeframe: (next: ChartTimeframe) => void;
  showOverlays: boolean; setShowOverlays: (next: boolean) => void;
  showExtendedHours: boolean; onToggleExtended: () => void; draftAction?: ReactNode;
  data?: ChartEvidence; liveBars: readonly ChartStreamBar[]; feed: ChartFeedState;
  onReview?: () => void; registerAlert: RegisterChartAlert;
  chartReady: boolean; offline: boolean; hasCandles: boolean; retry?: () => void;
}) {
  return <div className="ideas-row chart-topbar">
    <div><h2 className="sr-only">{name.symbol} chart</h2>
      {hasCandles && (offline ? <div className="chart-last-available"><strong>Last available · Broker disconnected</strong>
        <ChartReading data={data} bars={liveBars} /></div>
        : <ChartReading data={data} bars={liveBars} state={supportsChartStream(timeframe) ? feed : undefined} retry={retry} />)}
    </div>
    <div className="ideas-row chart-controls">
      <Picker label="Timeframe" accessibleLabel="Chart timeframe" value={timeframe} groups={chartTimeframeGroups} onChange={setTimeframe} />
      <Button type="button" aria-pressed={showOverlays} disabled={!isIntradayTimeframe(timeframe)}
        onClick={() => setShowOverlays(!showOverlays)} title={!isIntradayTimeframe(timeframe) ? "Available on intraday charts" : undefined}>Key levels &amp; VWAP</Button>
      <Button type="button" aria-pressed={showExtendedHours} onClick={onToggleExtended}
        title="Display-only extended hours candles. Orders remain regular hours (RTH) only.">
        Extended hrs {showExtendedHours ? "On" : "Off"}
      </Button>
      {chartReady && <ChartPriceAlert key={name.conid} stock={name} register={registerAlert}
        initialPrice={liveBars[liveBars.length - 1]?.candle.close ?? data?.candles[data.candles.length - 1]?.close} />}
      {!chartReady && !offline && <Button type="button" aria-label="Price alert" disabled><Bell size={17} aria-hidden="true" /></Button>}
      {chartReady && draftAction}
      {onReview && <Button type="button" onClick={onReview}>Review chart</Button>}
    </div>
  </div>;
}

function ChartWorkspace({ name, preset, setPreset, active, toggle, showOverlays, setShowOverlays, setupContext,
  showExtendedHours, onToggleExtended, draftPanel, draftAction, planLevels, data, liveBars,
  feed, history: { query, connection, connectionId }, historyMessage, retry, retryChart }: {
  name: Candidate; preset: ChartViewportPreset; setPreset: (next: ChartViewportPreset) => void;
  active: readonly ChartIndicatorId[]; toggle: (id: ChartIndicatorId) => void;
  showOverlays: boolean; setShowOverlays: (next: boolean) => void;
  showExtendedHours: boolean; onToggleExtended: () => void;
  draftPanel?: ReactNode; draftAction?: ReactNode; planLevels?: ChartPlanLevelDraft;
  data?: ChartEvidence; liveBars: readonly ChartStreamBar[]; feed: ChartFeedState;
  history: ReturnType<typeof useChartHistory>; historyMessage: string | null; retry?: () => void;
  setupContext?: SetupReviewSelection;
  retryChart: () => Promise<unknown>;
}) {
  const hasCandles = !!(data?.candles.length || liveBars.length);
  const { timeframe } = preset;
  const boundSetup = setupContext?.connection_id === connectionId && setupContext?.conid === name.conid
    ? setupContext : undefined;
  const candles = query.data?.timeframe === timeframe ? query.data.candles : undefined;
  const observedBar = candles?.[candles.length - 1];
  const [prepareAlert, registerAlert] = useState<PrepareChartAlert>();
  const chartReview = useWorkspaceReview(draftPanel ? null : {
    label: `${name.symbol} · ${chartCandleLabel(timeframe)} chart`,
    automatic: 10,
    observedAt: observedBar ? new Date(observedBar.time * 1000).toISOString() : null,
    evidenceKey: String(showExtendedHours),
    selection: {
      ...boundSetup, kind: "chart", conid: name.conid, timeframe, connection_id: connectionId,
      ...(observedBar && !query.isError && query.data?.chart_ref
        ? { chart_ref: query.data.chart_ref, include_extended: showExtendedHours } : {}),
    },
  }, boundSetup && prepareAlert ? { prepareAlert } : undefined);
  const offline = connection === "disconnected" || connection === "unavailable";
  const chartReady = connection === "connected" && hasCandles && !query.isError && data?.timeframe === timeframe;
  const emptyReason = connection === "disconnected" ? "disconnected" : connection === "unavailable" ? "connection-unavailable"
    : query.isPending || query.isFetching ? "loading" : "history-unavailable";
  const saveRange = (range: ChartRange) => setPreset({ timeframe: timeframeForChartRange(range, timeframe), range });
  const resetKey = `${name.conid}:${timeframe}:${showExtendedHours}`;
  const placeholder = (reason: ChartUnavailableReason, onRetry?: () => void) =>
    <EmptyChartSurface symbol={name.symbol} preset={preset} saveRange={saveRange} reason={reason} onRetry={onRetry} />;
  const issues = [...new Set(query.data?.issues ?? [])];
  return <section id={chartReview.id} tabIndex={-1}><ChartTopBar onReview={chartReview.open} registerAlert={registerAlert} name={name} timeframe={timeframe}
    setTimeframe={(next) => setPreset({ timeframe: next, range: defaultChartRange(next) })}
    showOverlays={showOverlays} setShowOverlays={setShowOverlays}
    showExtendedHours={showExtendedHours} onToggleExtended={onToggleExtended}
    draftAction={draftAction} data={data} liveBars={liveBars} feed={feed}
    chartReady={chartReady} offline={offline} hasCandles={hasCandles} retry={retry} />
    {showExtendedHours && <p className="chart-rth-notice" role="status">Extended hours display only — all orders remain regular trading hours (RTH) only.</p>}
    <ChartPlotLayout draftPanel={draftPanel}>
      <PriceChartBoundary resetKey={resetKey} onRetry={retryChart}
        recovery={(recover, retrying) => placeholder(retrying ? "loading" : "renderer-unavailable", recover)}>
        <PriceChart name={name} data={data} active={active} toggle={toggle} preset={preset} saveRange={saveRange}
          planLevels={planLevels} showOverlays={showOverlays} historyMessage={offline ? null : historyMessage}
          liveBars={liveBars} empty={placeholder(emptyReason, retry)} />
      </PriceChartBoundary>
      <MicrostructureCard conid={name.conid} symbol={name.symbol} connection={connection} connectionId={connectionId}
        entry={planLevels?.entry != null && Number.isFinite(planLevels.entry) && planLevels.entry > 0
          ? { price: planLevels.entry, direction: planLevels.direction } : null} />
    </ChartPlotLayout>
    {hasCandles && !offline && query.data && <>
      <IndicatorCoverage data={query.data} active={active} />
      {issues.map((issue) => <p key={issue} role="status">{issue}</p>)}</>}
  </section>;
}
