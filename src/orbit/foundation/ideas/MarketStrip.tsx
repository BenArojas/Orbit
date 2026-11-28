import { Link } from "react-router-dom";
import type { MarketAssessmentResponse, MarketInstrumentEvidence } from "@/modules/parallax/api";
import { valueText } from "./api";
import type { IdeasMarket } from "./useIdeasMarket";

const price = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const clock = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });

export function MarketStrip({ connection, assessment, liveIndices }: IdeasMarket) {
  const market = assessment.data;
  const connected = connection === "connected";
  const hasEvidence = market?.evidence_session || market?.indices.some((item) => item.close != null);
  return <section className="foundation-card market-strip" aria-label="Market overview">
    {!connected && <div className="market-connection">
      <div role="status"><strong>{connection === "checking" ? "Checking broker connection…" : connection === "disconnected" ? "Broker disconnected" : "Broker status unavailable"}</strong>
        <p>{hasEvidence ? "Showing the last available market data." : connection === "checking" ? "Market data will appear when the broker is ready." : "Connect your paper broker for market data and setup scans."}</p></div>
      {connection !== "checking" && <Link to="/settings">Paper broker connection</Link>}
    </div>}
    {connected && <dl className="market-summary market-prices" aria-label="Index prices">
      {liveIndices.map((index) => <IndexPrice key={index.symbol} index={index} />)}
    </dl>}
    {hasEvidence && market && <CompletedSession market={market} />}
    {connected && !hasEvidence && <p className="market-message" role="status">
      {assessment.isFetching ? "Loading completed-session evidence…" : "Completed-session evidence is unavailable. Orbit will check again automatically."}
    </p>}
    {market && (hasEvidence || connected) && <details><summary>How Orbit reads the market</summary>
      <ul>{[...market.indices, ...market.sectors].map((item) => <MarketInstrument key={item.symbol} item={item} />)}</ul>
      {market.issues.map((issue) => <p key={issue}>{issue}</p>)}
    </details>}
  </section>;
}

function IndexPrice({ index }: { index: IdeasMarket["liveIndices"][number] }) {
  const value = index.candle?.close ?? index.close;
  const at = index.candle && clock.format(index.candle.time * 1000);
  const status = at ? `${index.feed === "updating" ? "Updated" : "Last bar"} ${at} ET`
    : index.close != null ? `Close${index.session ? ` · ${index.session}` : ""}` : index.feed === "closed" ? "Market closed" : "Awaiting price";
  return <div><dt>{index.symbol}</dt><dd>{value == null ? "—" : price.format(value)}</dd><span>{status}</span></div>;
}

function CompletedSession({ market }: { market: MarketAssessmentResponse }) {
  const { participation } = market;
  const spyTrend = market.indices.find(({ symbol }) => symbol === "SPY")?.trend;
  return <div className="market-session">
    <p>Completed session{market.evidence_session ? ` · ${market.evidence_session}` : ""}</p>
    <dl className="market-summary">
      <div><dt>Market stance</dt><dd className="market-stance" data-stance={market.posture}>{market.posture ?? "Pending"}</dd></div>
      <div><dt>SPY trend</dt><dd>{spyTrend ?? "Pending"}</dd></div>
      <div><dt>Sectors above 50-day avg.</dt><dd>{participation.available ? `${participation.confirmed_above} of ${participation.total} confirmed` : "Pending"}</dd>
        {participation.missing > 0 && <span>{participation.available} of {participation.total} available</span>}</div>
    </dl>
  </div>;
}

function MarketInstrument({ item }: { item: MarketInstrumentEvidence }) {
  return <li><strong>{item.symbol}</strong> · {item.unavailable_reason ?? `${item.trend ?? "Trend unavailable"} · Close ${valueText(item.close)} · 21-day EMA ${valueText(item.ema21)} · 50-day SMA ${valueText(item.sma50)}`}</li>;
}
