import { Picker } from "../components/Picker";
import { useEffect, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { chartTimeframeGroups, isIntradayTimeframe, type ChartTimeframe } from "@/types/chartTimeframe";
import type { StrengthBenchmark, StrengthReading } from "@/types/strengthCompare";
import { errorText, type Candidate } from "./api";
import HistoricalCompare from "./HistoricalCompare";
import { SectorRotationStrip } from "./SectorRotationStrip";
import { StrengthCompareChart } from "./StrengthCompareChart";
import { compareStrength } from "./strengthComparison";
import type { CompareScaleMode } from "./strengthNormalization";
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

function StrengthCard({ label, symbol, reading, issue, active, intraday, onClick, disabled }: {
  label: string; symbol: string | null; reading: StrengthReading | null; issue?: string | null;
  active: boolean; intraday: boolean; onClick: () => void; disabled?: boolean;
}) {
  const tone = !reading || Math.abs(reading.gap) < .01 ? "flat" : reading.gap > 0 ? "up" : "down";
  const verdict = reading ? (tone === "up" ? "Stronger" : tone === "down" ? "Weaker" : "In line") : "Unavailable";
  const anchorText = reading
    ? intraday
      ? (reading.anchoredAtOpen ? "since the open" : `since ${sessionClock.format(reading.start * 1000)} ET`)
      : `since ${dateLabel.format(reading.start * 1000)}`
    : null;
  const asOfText = reading
    ? (intraday ? `${sessionClock.format(reading.asOf * 1000)} ET bar${reading.forming ? " · forming" : ""}` : `Through ${dateLabel.format(reading.asOf * 1000)}`)
    : null;
  return <button type="button" className="strength-card" data-tone={tone} data-active={active} disabled={disabled} onClick={onClick}>
    <div className="strength-card-top">
      <span className="strength-card-label">{label}{symbol ? ` · ${symbol}` : ""}</span>
      {asOfText && <span className="strength-card-time">{asOfText}</span>}
    </div>
    <div className="strength-card-main">
      <strong className="strength-card-verdict">{verdict}</strong>
      {reading
        ? <span className="strength-card-gap"><output>{points(reading.gap)} pts</output> {anchorText}</span>
        : <span className="strength-detail">{issue ?? (intraday ? "Waiting for a shared opening bar." : "Needs shared completed bars.")}</span>}
    </div>
  </button>;
}

function StrengthToolbar({ name, candidates, timeframe, benchmark, scaleMode, sectorSymbol, sectorAvailable, sessionText, onSelect, setTimeframe, setBenchmark, setScaleMode }: CompareProps & {
  timeframe: ChartTimeframe; benchmark: StrengthBenchmark; scaleMode: CompareScaleMode;
  sectorSymbol: string | null; sectorAvailable: boolean; sessionText: string;
  setTimeframe: (timeframe: ChartTimeframe) => void; setBenchmark: (value: StrengthBenchmark) => void; setScaleMode: (mode: CompareScaleMode) => void;
}) {
  const choices = candidates.some((item) => item.conid === name.conid) ? candidates : [name, ...candidates];
  return <div className="compare-bar">
    <div className="compare-pickers">
      <Picker label="Stock" accessibleLabel="Compare stock" value={String(name.conid)}
        groups={[{ items: choices.map((item) => ({ value: String(item.conid), label: item.symbol })) }]}
        onChange={(value) => { const selected = choices.find((item) => item.conid === Number(value)); if (selected) onSelect(selected); }} />
      <Picker label="Timeframe" accessibleLabel="Strength timeframe" value={timeframe}
        groups={chartTimeframeGroups} onChange={setTimeframe} />
      <Picker label="Benchmark" accessibleLabel="Benchmark on chart" value={benchmark} onChange={setBenchmark}
        groups={[{ items: [
          { value: "market", label: "Market · SPY" },
          { value: "sector", label: sectorSymbol ? `Sector · ${sectorSymbol}` : "Sector", disabled: !sectorAvailable },
        ] }]} />
    </div>
    <div className="compare-bar-meta">
      <div className="compare-seg" role="group" aria-label="Chart scale">
        <Button aria-pressed={scaleMode === "relative"} onClick={() => setScaleMode("relative")}>Relative %</Button>
        <Button aria-pressed={scaleMode === "price"} onClick={() => setScaleMode("price")}>Price</Button>
      </div>
      <span className="compare-session-note">{sessionText}</span>
    </div>
  </div>;
}

function StrengthError({ error, retry, previous = false }: { error: unknown; retry: () => void; previous?: boolean }) {
  return <div role="status">{errorText(error)}{previous ? " Showing the previous comparison. " : " "}
    <Button onClick={retry}>Retry comparison</Button>
  </div>;
}

function StrengthBody({ display, name, timeframe, selected, scaleMode, intraday, closed, marketFeed, sectorFeed, stockFeed, queryError, onRetry, setBenchmark }: {
  display: NonNullable<ReturnType<typeof useStrengthComparison>["display"]>;
  name: Candidate; timeframe: ChartTimeframe; selected: StrengthBenchmark; scaleMode: CompareScaleMode;
  intraday: boolean; closed: boolean; stockFeed: string; marketFeed: string; sectorFeed: string;
  queryError: unknown; onRetry: () => void; setBenchmark: (v: StrengthBenchmark) => void;
}) {
  const { snapshot, stock, market, sector } = display;
  const ticker = snapshot.stock.symbol ?? (snapshot.stock.conid === name.conid ? name.symbol : String(snapshot.stock.conid));
  const reference = snapshot[selected];
  const referenceSymbol = reference.symbol ?? "Benchmark";
  const feed = selected === "market" ? marketFeed : sectorFeed;
  const transitioning = snapshot.timeframe !== timeframe || snapshot.stock.conid !== name.conid;
  const benchmarkBars = selected === "market" ? market : sector;
  const canShowPlot = stock.length > 0 || benchmarkBars.length > 0 || transitioning;
  return <>
    {queryError ? <StrengthError error={queryError} retry={onRetry} previous={transitioning} /> : null}
    {!queryError && transitioning && <p role="status">Loading {name.symbol} · {frameLabel(timeframe)}…</p>}
    {!closed && intraday && !transitioning && (stockFeed === "unavailable" || (reference.conid && feed === "unavailable")) && <p role="status">Live updates interrupted. Showing the latest available bars.</p>}
    <div className="strength-summary">
      <StrengthCard label="Market" symbol={snapshot.market.symbol} reading={compareStrength(stock, market, snapshot.session)}
        issue={snapshot.market.issue} active={selected === "market"} intraday={intraday} onClick={() => setBenchmark("market")} />
      <StrengthCard label="Sector" symbol={snapshot.sector.symbol} reading={compareStrength(stock, sector, snapshot.session)}
        issue={snapshot.sector.issue} active={selected === "sector"} intraday={intraday}
        disabled={!snapshot.sector.conid} onClick={() => setBenchmark("sector")} />
    </div>
    {!stock.length && snapshot.stock.issue && <p role="status">{snapshot.stock.issue}</p>}
    {canShowPlot && <>
      <div className="strength-legend">
        <strong><i aria-hidden="true" />{ticker}{scaleMode === "relative" ? " (% from start)" : " · left axis"}</strong>
        <strong><i aria-hidden="true" />{referenceSymbol}{scaleMode === "relative" ? " (% from start)" : " · right axis"}</strong>
        <span>{ticker} volume below</span>
      </div>
      <StrengthCompareChart stock={{ symbol: ticker, bars: stock }} benchmark={{ symbol: referenceSymbol, bars: benchmarkBars }}
        timeframe={snapshot.timeframe} windowKey={snapshot.session?.date ?? ""} mode={scaleMode} />
    </>}
  </>;
}

function StrengthResults({ name, candidates, onSelect, timeframe, setTimeframe, benchmark, setBenchmark, scaleMode, setScaleMode, onSectorChange }: CompareProps & {
  timeframe: ChartTimeframe; benchmark: StrengthBenchmark; scaleMode: CompareScaleMode;
  setTimeframe: (t: ChartTimeframe) => void; setBenchmark: (v: StrengthBenchmark) => void; setScaleMode: (m: CompareScaleMode) => void;
  onSectorChange: (symbol: string | null) => void;
}) {
  const { query, display, stockFeed, marketFeed, sectorFeed } = useStrengthComparison(name.conid, timeframe);
  const snapshot = display?.snapshot;
  const sectorSymbol = snapshot?.sector.symbol ?? null;
  useEffect(() => { onSectorChange(sectorSymbol); }, [sectorSymbol, onSectorChange]);
  const selected: StrengthBenchmark = benchmark === "sector" && snapshot?.sector.conid ? "sector" : "market";
  const intraday = snapshot ? isIntradayTimeframe(snapshot.timeframe) : isIntradayTimeframe(timeframe);
  const closed = !!snapshot?.session && (!snapshot.session.is_open || stockFeed === "closed");
  const sessionText = snapshot
    ? `${snapshot.session ? `${closed ? "Last session" : "Regular session"} · ${snapshot.session.date} · ET` : "Completed bars"} · ${frameLabel(snapshot.timeframe)}`
    : frameLabel(timeframe);

  return <div className="strength-results" aria-busy={query.isFetching}>
    <StrengthToolbar name={name} candidates={candidates} onSelect={onSelect} timeframe={timeframe} setTimeframe={setTimeframe}
      benchmark={selected} setBenchmark={setBenchmark} scaleMode={scaleMode} setScaleMode={setScaleMode}
      sectorSymbol={sectorSymbol} sectorAvailable={!!snapshot?.sector.conid} sessionText={sessionText} />
    {!display
      ? (query.error ? <StrengthError error={query.error} retry={() => void query.refetch()} /> : <p role="status">Loading strength comparison…</p>)
      : <StrengthBody display={display} name={name} timeframe={timeframe} selected={selected} scaleMode={scaleMode}
          intraday={intraday} closed={closed} stockFeed={stockFeed} marketFeed={marketFeed} sectorFeed={sectorFeed}
          queryError={query.error} onRetry={() => void query.refetch()} setBenchmark={setBenchmark} />}
  </div>;
}

export default function Compare({ name, candidates, onSelect }: CompareProps) {
  const [view, setView] = useState<"strength" | "returns">("strength");
  const [timeframe, setTimeframe] = useState<ChartTimeframe>("1min");
  const [benchmark, setBenchmark] = useState<StrengthBenchmark>("market");
  const [scaleMode, setScaleMode] = useState<CompareScaleMode>("relative");
  const [sectorSymbol, setSectorSymbol] = useState<string | null>(null);
  return <section className="strength-compare" aria-label={`${name.symbol} comparison`}>
    <div className="compare-head">
      <div className="compare-seg" role="group" aria-label="Compare view">
        <Button aria-pressed={view === "strength"} onClick={() => setView("strength")}>Strength</Button>
        <Button aria-pressed={view === "returns"} onClick={() => setView("returns")}>Returns</Button>
      </div>
    </div>
    <SectorRotationStrip highlightSector={sectorSymbol} />
    {view === "strength"
      ? <StrengthResults name={name} candidates={candidates} onSelect={onSelect} timeframe={timeframe} setTimeframe={setTimeframe}
          benchmark={benchmark} setBenchmark={setBenchmark} scaleMode={scaleMode} setScaleMode={setScaleMode} onSectorChange={setSectorSymbol} />
      : <HistoricalCompare key={name.conid} name={name} onSectorChange={setSectorSymbol} />}
  </section>;
}
