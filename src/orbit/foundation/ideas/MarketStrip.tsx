import { Link } from "react-router-dom";
import { Button } from "@ui-sdk/react/button";
import { Info } from "lucide-react";
import type { MarketAssessmentResponse, MarketExtendedQuote } from "@/modules/parallax/api";
import { easternMarketDate } from "./marketIndexReading";
import type { SectorAheadSummary } from "@/types/ideasDiscovery";
import type { IdeasMarket } from "./useIdeasMarket";

const price = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const dollarMove = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", signDisplay: "exceptZero" });
const percentMove = new Intl.NumberFormat("en-US", { style: "percent", signDisplay: "exceptZero", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const clock = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
const datedClock = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
const date = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeZone: "UTC" });

export function MarketStrip({ connection, assessment, liveIndices, detailsOpen, onToggleDetails, detailsId, sectorSummary }: IdeasMarket & {
  detailsOpen: boolean; onToggleDetails: () => void; detailsId: string; sectorSummary?: SectorAheadSummary;
}) {
  const market = assessment.data;
  const connected = connection === "connected";
  const hasEvidence = market?.evidence_session || market?.indices.some((item) => item.close != null);
  return <section className="foundation-card market-strip" aria-label="Market overview">
    <div className="market-header">
      <div><h2>Market overview</h2><span>Change vs. prior close</span></div>
      {market && (hasEvidence || connected) && <Button type="button" aria-expanded={detailsOpen}
        aria-controls={detailsOpen ? detailsId : undefined} onClick={onToggleDetails}>
        <Info size={15} aria-hidden="true" />How Orbit reads the market
      </Button>}
    </div>
    {!connected && <MarketConnection connection={connection} hasEvidence={!!hasEvidence} />}
    <dl className="market-prices" aria-label="Index prices and daily moves">
      {liveIndices.map((index) => <IndexPrice key={index.symbol} index={index} connected={connected} />)}
    </dl>
    {hasEvidence && market && <CompletedSession market={market} sectorSummary={sectorSummary} />}
    {connected && !hasEvidence && <p className="market-message" role="status">
      {assessment.isFetching ? "Loading completed-session evidence…" : "Completed-session evidence is unavailable. Orbit will check again automatically."}
    </p>}
  </section>;
}

function MarketConnection({ connection, hasEvidence }: { connection: IdeasMarket["connection"]; hasEvidence: boolean }) {
  const checking = connection === "checking";
  const title = checking ? "Checking broker connection…" : connection === "disconnected" ? "Broker disconnected" : "Broker status unavailable";
  const detail = hasEvidence ? "Showing the last available market data."
    : checking ? "Market data will appear when the broker is ready." : "Connect your paper broker for market data and setup scans.";
  return <div className="market-connection">
    <div role="status"><strong>{title}</strong><p>{detail}</p></div>
    {!checking && <Link to="/settings">Broker connection</Link>}
  </div>;
}

function ExtendedPriceRow({ extended }: { extended: MarketExtendedQuote }) {
  const label = extended.session === "pre_market" ? "Pre-market" : "After-hours";
  const today = easternMarketDate(Date.now() / 1000);
  const sameDay = easternMarketDate(extended.timestamp) === today;
  const timeText = (sameDay ? clock : datedClock).format(extended.timestamp * 1000);
  const direction = extended.change == null || extended.change === 0 ? "flat" : extended.change > 0 ? "up" : "down";
  return <dd className="market-quote-extended">
    <span className="market-ext-label">{label}</span>
    <strong>{price.format(extended.price)}</strong>
    {extended.change != null && extended.change_percent != null && (
      <span className="market-ext-move" data-direction={direction}>
        {dollarMove.format(extended.change)} ({percentMove.format(extended.change_percent)})
      </span>
    )}
    <span className="market-ext-time">· {timeText} ET</span>
  </dd>;
}

function IndexPrice({ index, connected }: { index: IdeasMarket["liveIndices"][number]; connected: boolean }) {
  const { value, source, change, live, timestamp, session, extended } = index.reading;
  const status = source === "pending" ? "Updating…"
    : timestamp !== null
      ? `${live ? "Updated" : "Last bar"} ${(live ? clock : datedClock).format(timestamp * 1000)} ET`
      : value !== null ? `Close${session ? ` · ${session}` : ""}`
        : index.feed === "closed" ? "Market closed" : connected ? "Awaiting price" : "Price unavailable";
  const direction = !change || change.amount === 0 ? "flat" : change.amount > 0 ? "up" : "down";
  return <div className="market-quote">
    <dt><strong>{index.symbol}</strong><span>{index.name}</span></dt>
    <dd className="market-quote-value"><strong>{value === null ? "—" : price.format(value)}</strong><span>{status}</span></dd>
    <dd className="market-quote-move" data-direction={direction}>
      {change ? <><span>{dollarMove.format(change.amount)}</span><span className="market-change-pct">{percentMove.format(change.percent)}</span></>
        : <span title="Daily change unavailable">—<span className="sr-only"> Daily change unavailable</span></span>}
    </dd>
    {extended && <ExtendedPriceRow extended={extended} />}
  </div>;
}

function CompletedSession({ market, sectorSummary }: { market: MarketAssessmentResponse; sectorSummary?: SectorAheadSummary }) {
  const { participation } = market;
  const spyTrend = market.indices.find(({ symbol }) => symbol === "SPY")?.trend;
  const showAhead = sectorSummary && sectorSummary.available > 0;
  return <div className="market-session">
    <dl className="market-summary">
      <div><dt>Completed session</dt>
        <dd>{market.evidence_session ? <time dateTime={market.evidence_session}>{date.format(new Date(market.evidence_session))}</time> : "Pending"}</dd></div>
      <div><dt>Prior stance</dt><dd className="market-stance" data-stance={market.posture}>{market.posture ?? "Pending"}</dd></div>
      <div><dt>SPY trend</dt><dd className="market-trend">{spyTrend ?? "Pending"}</dd></div>
      <div><dt>{showAhead ? "Ahead of SPY · 5D" : "Sectors above 50-day average"}</dt>
        {showAhead ? (
          <dd className="market-sector-pips">
            <span>{sectorSummary.ahead} / {sectorSummary.available}</span>
            <span className="market-pips-track" aria-hidden="true">
              {Array.from({ length: sectorSummary.available }, (_, idx) => (
                <span key={idx} className="market-pip" data-ahead={idx < sectorSummary.ahead} />
              ))}
            </span>
          </dd>
        ) : (
          <dd>{participation.available ? `${participation.confirmed_above} of ${participation.total} confirmed` : "Pending"}</dd>
        )}
        {showAhead && sectorSummary.available < sectorSummary.total && (
          <span>{sectorSummary.available} of {sectorSummary.total} available</span>
        )}
        {!showAhead && participation.missing > 0 && <span>{participation.available} of {participation.total} available</span>}
      </div>
    </dl>
  </div>;
}
