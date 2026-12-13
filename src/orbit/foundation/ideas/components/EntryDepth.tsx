import { Fragment, useEffect, useRef, useState, type CSSProperties } from "react";
import type { AggregatedDepthBar, DepthView, EntryDepthProps, MicrostructureSnapshot } from "@/types/microstructure";
import { TermHint } from "../../components/TermHint";
import { formatPrice, selectVisibleBars, toPriceUnits } from "../domain/depthView";

const etTimeFmt = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
const etSecondFmt = new Intl.DateTimeFormat("en-US", {
  hour: "numeric", minute: "2-digit", second: "2-digit", timeZone: "America/New_York",
});

function formatRvolMeta(rvol?: MicrostructureSnapshot): string | null {
  if (!rvol || rvol.rvol == null) return null;
  const parts: string[] = [];
  if (rvol.rvol_as_of) {
    const parsed = Date.parse(rvol.rvol_as_of);
    if (Number.isFinite(parsed)) parts.push(`as of ${etTimeFmt.format(parsed)} ET`);
  }
  if (typeof rvol.rvol_sessions === "number" && rvol.rvol_sessions > 0) {
    parts.push(`${rvol.rvol_sessions}d`);
  }
  return parts.length ? parts.join(" · ") : null;
}

function useCompactWidth(ref: React.RefObject<HTMLElement | null>): boolean {
  const [compact, setCompact] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const update = (width: number) => setCompact(width > 0 && width < 560);
    update(el.getBoundingClientRect().width);
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width ?? 0;
      update(width);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [ref]);
  return compact;
}

function DepthSummary({ view }: { view: DepthView }) {
  const lastDepth = view.lastDepthAtMs ? etSecondFmt.format(view.lastDepthAtMs) : null;
  if (view.entry) {
    const dirLabel = view.entry.direction === "long" ? "Long" : "Short";
    return <aside className="micro-summary" aria-label="Draft entry liquidity summary">
      <span className="micro-eyebrow">Draft entry · {dirLabel}</span>
      <p className="micro-hero-value">${formatPrice(view.entry.price)}</p>
      {view.entryDistanceLabel && <p className="micro-distance">{view.entryDistanceLabel}</p>}
      {!view.entryDistanceLabel && view.quoteDelayed && <p className="micro-distance">Delayed quote · comparisons paused</p>}
      {view.entrySummaryText && <p className="micro-entry-note" data-relation={view.entryRelation.kind}>{view.entrySummaryText}</p>}
      {view.mode !== "depth" && (view.bestBid !== null || view.bestAsk !== null) && (
        <p className="micro-subquote">
          {view.quoteSourceLabel ?? "Quote"}:{" "}
          <span className="micro-bid">{view.bestBid !== null ? formatPrice(view.bestBid) : "—"}</span>
          {" / "}
          <span className="micro-ask">{view.bestAsk !== null ? formatPrice(view.bestAsk) : "—"}</span>
        </p>
      )}
    </aside>;
  }
  const source = view.quoteSourceLabel ?? view.depthSourceLabel;
  return <aside className="micro-summary" aria-label="Best bid and ask summary">
    <span className="micro-eyebrow">Best bid / ask{source ? ` · ${source}` : ""}</span>
    <p className="micro-hero-value micro-best-pair">
      <span className="micro-bid">{view.bestBid !== null ? formatPrice(view.bestBid) : "—"}</span>
      <span className="micro-ask">{view.bestAsk !== null ? formatPrice(view.bestAsk) : "—"}</span>
    </p>
    {view.statusLabel === "No recent depth" && lastDepth && (
      <p className="micro-distance">Last depth {lastDepth} ET</p>
    )}
  </aside>;
}

function DepthBarColumn({ bar }: { bar: AggregatedDepthBar }) {
  const barPx = Math.max(6, Math.round((bar.heightPct / 100) * 72));
  const heightStyle = { "--bar-px": `${barPx}px` } as CSSProperties;
  return <div className="micro-col" data-side={bar.side} data-entry-match={bar.isEntryMatch ? "true" : undefined}>
    {bar.isEntryMatch && <span className="micro-match-side">{bar.side === "ask" ? "Ask" : "Bid"}</span>}
    <strong className="micro-size">{bar.size.toLocaleString("en-US")}</strong>
    <i className="micro-bar" style={heightStyle} aria-hidden="true" />
    <span className="micro-price">{formatPrice(bar.price)}</span>
  </div>;
}

function DepthPlot({ view, compact }: { view: DepthView; compact: boolean }) {
  const { bars, disclosure } = selectVisibleBars(view, compact);
  const hasBids = bars.some((b) => b.side === "bid");
  const hasAsks = bars.some((b) => b.side === "ask");
  const entryUnits = view.entry ? toPriceUnits(view.entry.price) : null;
  const betweenAfter = view.entryRelation.kind === "between" && entryUnits !== null
    ? bars.findIndex((bar, idx) => idx < bars.length - 1 && bar.priceUnits < entryUnits && entryUnits < bars[idx + 1].priceUnits)
    : -1;
  return <div className="micro-plot-wrap">
    <div className="micro-sides" aria-hidden="true">
      {hasBids ? <span className="micro-bid">Bids</span> : <span />}
      {hasAsks ? <span className="micro-ask">Asks</span> : <span />}
    </div>
    <div className="micro-plot" role="img" aria-label={`Displayed order book with ${bars.length} price levels`}>
      {bars.map((bar, idx) => <Fragment key={`${bar.side}:${bar.priceUnits}`}>
        <DepthBarColumn bar={bar} />
        {idx === betweenAfter && (
          <div className="micro-between-marker" title="Draft entry between levels" aria-hidden="true"><span /></div>
        )}
      </Fragment>)}
    </div>
    {disclosure && <p className="micro-clipped-note">{disclosure}</p>}
    <ul className="sr-only" aria-label="Displayed depth levels">
      {bars.map((bar) => (
        <li key={`sr:${bar.side}:${bar.priceUnits}`}>
          {bar.side === "bid" ? "Bid" : "Ask"} ${formatPrice(bar.price)}: displayed size {bar.size.toLocaleString("en-US")}
          {bar.isEntryMatch ? " (matches draft entry)" : ""}
        </li>
      ))}
    </ul>
  </div>;
}

function DepthFallback({ view }: { view: DepthView }) {
  const lastDepth = view.lastDepthAtMs ? etSecondFmt.format(view.lastDepthAtMs) : null;
  const heading = view.mode === "unavailable" || view.statusLabel === "Level 2 unavailable"
    ? "Level 2 unavailable"
    : view.statusDetail === "Waiting for IBKR market depth."
      ? "Waiting for depth"
    : view.statusLabel === "No recent depth"
      ? "No recent depth"
      : view.statusLabel === "Depth reset"
        ? "Depth reset"
        : view.mode === "quote_only"
          ? "Level 2 unavailable"
          : view.statusLabel;
  return <div className="micro-fallback">
    <h4>{heading}</h4>
    <p>{view.statusDetail ?? "Waiting for IBKR market depth."}</p>
    {view.statusLabel === "No recent depth" && lastDepth && (
      <p className="micro-fallback-meta">Last valid depth at {lastDepth} ET</p>
    )}
  </div>;
}

export function EntryDepth({ symbol, view, rvol }: EntryDepthProps) {
  const cardRef = useRef<HTMLElement>(null);
  const compact = useCompactWidth(cardRef);
  const rvolMeta = formatRvolMeta(rvol);
  const rvolText = rvol?.rvol == null ? "—" : `${rvol.rvol.toFixed(1)}×`;
  return <section ref={cardRef} className="foundation-card microstructure-card" aria-label={`${symbol} liquidity and depth`}>
    <header className="micro-head">
      <div className="micro-head-left">
        <h3>Liquidity</h3>
        <span className="micro-status" data-tone={view.statusTone}>
          <i className="micro-dot" aria-hidden="true" />
          {view.statusLabel}
        </span>
      </div>
      <div className="micro-metrics">
        <span className="micro-metric">Spread <b>{view.spreadLabel ?? "—"}</b></span>
        <span className="micro-metric" title={rvolMeta ?? undefined}>
          <TermHint term="rvol" /> <b>{rvolText}</b>
          {rvolMeta && <span className="micro-rvol-meta">({rvolMeta})</span>}
        </span>
      </div>
    </header>
    <div className="micro-body" data-mode={view.mode}>
      <div>
        <DepthSummary view={view} />
        {view.mode === "depth" && view.statusDetail && <p className="micro-distance">{view.statusDetail}</p>}
      </div>
      {view.mode === "depth" ? <DepthPlot view={view} compact={compact} /> : <DepthFallback view={view} />}
    </div>
    <p className="sr-only" role="status" aria-live="polite">{view.announcement ?? ""}</p>
  </section>;
}
