import type { TradeStory } from "@/types/review";
import { activityTime } from "../reviewActivity";
import { ReviewDisclosure } from "./ReviewDisclosure";

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const ratio = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 });
const riskValue = (usdValue: string | null) => usdValue === null ? "Unavailable" : usd.format(Number(usdValue));

function TradeStoryRow({ trade }: { trade: TradeStory }) {
  const symbol = trade.symbol ?? `Contract ${trade.conid}`;
  const status = trade.status === "unresolved" ? "Needs reconciliation" : trade.status === "closed" ? "Closed" : "Open";
  const r = trade.realized_r === null ? null : `${ratio.format(Number(trade.realized_r))} R`;
  return <article aria-label={`${symbol} · ${trade.instrument === "option" ? "Option" : "Stock"}`}>
    <ReviewDisclosure action="Trade timeline" summary={<>
      <strong>{symbol}</strong><span>{trade.playbook}</span>
      <span>{r ?? status}</span><span>{trade.closed_at ? activityTime(trade.closed_at, true) + " ET" : "—"}</span>
    </>}>
      <dl className="review-results">
        <div><dt>Net realized</dt><dd>{riskValue(trade.net_realized_usd)}</dd></div>
        <div><dt>Planned risk</dt><dd>{riskValue(trade.planned_risk_usd)}</dd></div>
        <div><dt>Realized R</dt><dd>{r ?? "Unavailable"}</dd></div>
      </dl>
      <ol className="review-timeline">{trade.timeline.map((event) => <li key={event.id}>
        <strong>{event.label}</strong>
        {event.at ? <time dateTime={event.at}>{activityTime(event.at, true)} ET</time> : <span>Time not recorded</span>}
        {event.detail && <p>{event.detail}</p>}
      </li>)}</ol>
    </ReviewDisclosure>
  </article>;
}

export function TradeStories({ trades }: { trades: readonly TradeStory[] }) {
  return <section className="foundation-card review-sheet" aria-label="Trade stories">
    <header className="review-sheet-header"><h2>Trade stories</h2><span>{trades.length} {trades.length === 1 ? "story" : "stories"}</span></header>
    {trades.map((trade) => <TradeStoryRow key={trade.plan_id} trade={trade} />)}
  </section>;
}
