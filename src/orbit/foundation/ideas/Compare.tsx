import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { chartTimeframeGroups, isIntradayTimeframe, type ChartTimeframe } from "@/types/chartTimeframe";
import type { StrengthBenchmark, StrengthReading } from "@/types/strengthCompare";
import { errorText, type Candidate } from "./api";
import HistoricalCompare from "./HistoricalCompare";
import { StrengthCompareChart } from "./StrengthCompareChart";
import { compareStrength } from "./strengthComparison";
import { useStrengthComparison } from "./useStrengthComparison";

const sessionClock = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York", hour12: false });
const dateLabel = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const points = (n: number) => `${n > 0 ? "+" : ""}${n.toFixed(2)}`;
const frameLabel = (value: ChartTimeframe) => chartTimeframeGroups.flatMap(({ items }) => [...items]).find((frame) => frame.value === value)?.label ?? value;

interface CompareProps {
  name: Candidate;
  candidates: readonly Candidate[];
  onSelect: (candidate: Candidate) => void;
}

function StrengthCard({ label, symbol, reading, issue, active, intraday }: {
  label: string; symbol: string | null; reading: StrengthReading | null; issue?: string | null; active: boolean; intraday: boolean;
}) {
  const tone = !reading || Math.abs(reading.gap) < .01 ? "flat" : reading.gap > 0 ? "up" : "down";
  return <div className="strength-card" data-tone={tone} data-active={active}>
    <dt>{label}{symbol ? ` · ${symbol}` : ""}</dt>
    <dd>{reading ? tone === "up" ? "Stronger" : tone === "down" ? "Weaker" : "In line" : "Unavailable"}</dd>
    <dd className="strength-detail">{reading ? `${points(reading.gap)} pts ${intraday ? "since the open" : `since ${dateLabel.format(reading.start * 1000)}`}`
      : issue ?? (intraday ? "Waiting for a shared opening bar." : "Needs shared completed bars.")}</dd>
    {reading && <dd className="strength-detail">{intraday ? `${sessionClock.format(reading.asOf * 1000)} ET bar${reading.forming ? " · forming" : ""}` : `Through ${dateLabel.format(reading.asOf * 1000)}`}</dd>}
  </div>;
}

function StrengthControls({ name, candidates, timeframe, onSelect, setTimeframe }: CompareProps & {
  timeframe: ChartTimeframe; setTimeframe: (timeframe: ChartTimeframe) => void;
}) {
  const choices = candidates.some((item) => item.conid === name.conid) ? candidates : [name, ...candidates];
  return <div className="strength-controls">
    <label>Stock<select aria-label="Compare stock" value={name.conid} onChange={(event) => {
      const selected = choices.find((item) => item.conid === Number(event.target.value));
      if (selected) onSelect(selected);
    }}>{choices.map((item) => <option key={item.conid} value={item.conid}>{item.symbol}</option>)}</select></label>
    <label>Timeframe<select aria-label="Strength timeframe" value={timeframe} onChange={(event) => setTimeframe(event.target.value as ChartTimeframe)}>
      {chartTimeframeGroups.map(({ label, items }) => <optgroup key={label} label={label}>{items.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</optgroup>)}
    </select></label>
  </div>;
}

function StrengthError({ error, retry, previous = false }: { error: unknown; retry: () => void; previous?: boolean }) {
  return <div role="status">{errorText(error)}{previous ? " Showing the previous comparison. " : " "}
    <Button onClick={retry}>Retry comparison</Button>
  </div>;
}

function StrengthResults({ name, timeframe, benchmark, setBenchmark }: {
  name: Candidate; timeframe: ChartTimeframe; benchmark: StrengthBenchmark; setBenchmark: (value: StrengthBenchmark) => void;
}) {
  const { query, display, stockFeed, marketFeed, sectorFeed } = useStrengthComparison(name.conid, timeframe);
  if (!display) return query.error ? <StrengthError error={query.error} retry={() => void query.refetch()} />
    : <p role="status">Loading strength comparison…</p>;
  const { snapshot, stock, market, sector } = display;
  const intraday = isIntradayTimeframe(snapshot.timeframe);
  const selected = benchmark === "sector" && snapshot.sector.conid ? "sector" : "market";
  const ticker = snapshot.stock.symbol ?? (snapshot.stock.conid === name.conid ? name.symbol : String(snapshot.stock.conid));
  const reference = snapshot[selected];
  const referenceSymbol = reference.symbol ?? "Benchmark";
  const feed = selected === "market" ? marketFeed : sectorFeed;
  const closed = !!snapshot.session && (!snapshot.session.is_open || stockFeed === "closed");
  const transitioning = snapshot.timeframe !== timeframe || snapshot.stock.conid !== name.conid;
  const benchmarkBars = selected === "market" ? market : sector;
  const canShowPlot = stock.length > 0 || benchmarkBars.length > 0 || transitioning;
  return <div className="strength-results" aria-busy={query.isFetching}>
    <div className="strength-toolbar">
      <div className="strength-toggle" role="group" aria-label="Benchmark on chart">
        <Button aria-pressed={selected === "market"} onClick={() => setBenchmark("market")}>Market · SPY</Button>
        <Button aria-pressed={selected === "sector"} onClick={() => setBenchmark("sector")} disabled={!snapshot.sector.conid}>
          Sector{snapshot.sector.symbol ? ` · ${snapshot.sector.symbol}` : ""}
        </Button>
      </div>
      <span>{snapshot.session ? `${closed ? "Last session" : "Regular session"} · ${snapshot.session.date} · ET` : "Completed bars"} · {frameLabel(snapshot.timeframe)}</span>
    </div>
    {query.error && <StrengthError error={query.error} retry={() => void query.refetch()} previous={transitioning} />}
    {!query.error && transitioning && <p role="status">Loading {name.symbol} · {frameLabel(timeframe)}…</p>}
    {!closed && intraday && !transitioning && (stockFeed === "unavailable" || (reference.conid && feed === "unavailable")) && <p role="status">Live updates interrupted. Showing the latest available bars.</p>}
    <dl className="strength-summary">
      <StrengthCard label="Market" symbol={snapshot.market.symbol} reading={compareStrength(stock, market, snapshot.session)} issue={snapshot.market.issue} active={selected === "market"} intraday={intraday} />
      <StrengthCard label="Sector" symbol={snapshot.sector.symbol} reading={compareStrength(stock, sector, snapshot.session)} issue={snapshot.sector.issue} active={selected === "sector"} intraday={intraday} />
    </dl>
    {!stock.length && snapshot.stock.issue && <p role="status">{snapshot.stock.issue}</p>}
    {canShowPlot && <><div className="strength-legend"><strong>{ticker} · left axis</strong><strong>{referenceSymbol} · right axis</strong><span>{ticker} volume below</span></div>
      <StrengthCompareChart stock={{ symbol: ticker, bars: stock }} benchmark={{ symbol: referenceSymbol, bars: benchmarkBars }}
        timeframe={snapshot.timeframe} windowKey={snapshot.session?.date ?? ""} /></>}
  </div>;
}

export default function Compare({ name, candidates, onSelect }: CompareProps) {
  const [view, setView] = useState<"strength" | "returns">("strength");
  const [timeframe, setTimeframe] = useState<ChartTimeframe>("1min");
  const [benchmark, setBenchmark] = useState<StrengthBenchmark>("market");
  return <section className="strength-compare" aria-label={`${name.symbol} comparison`}>
    <div className="strength-toolbar">
      <h2>{name.symbol} Compare</h2>
      <div className="strength-toggle" role="group" aria-label="Compare view">
        <Button aria-pressed={view === "strength"} onClick={() => setView("strength")}>Strength</Button>
        <Button aria-pressed={view === "returns"} onClick={() => setView("returns")}>Returns</Button>
      </div>
    </div>
    {view === "strength" ? <>
      <StrengthControls name={name} candidates={candidates} onSelect={onSelect} timeframe={timeframe} setTimeframe={setTimeframe} />
      <StrengthResults name={name} timeframe={timeframe} benchmark={benchmark} setBenchmark={setBenchmark} />
    </> : <HistoricalCompare key={name.conid} name={name} />}
  </section>;
}
