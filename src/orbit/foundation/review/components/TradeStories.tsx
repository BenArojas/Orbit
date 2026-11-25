import type { TradeStory } from "@/types/review";

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const ratio = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 });

export function TradeStories({ trades }: { trades: readonly TradeStory[] }) {
  return <section className="foundation-card" aria-label="Trade stories">
    <h2>Trade stories</h2>
    {!trades.length && <p>No recorded Orbit trades yet.</p>}
    {trades.map((trade) => <article className="review-trade" key={trade.plan_id}>
      <h3>{trade.symbol ?? `Contract ${trade.conid}`} · {trade.instrument === "option" ? "Option" : "Stock"}</h3>
      <p>{trade.playbook} · {trade.status === "unresolved" ? "Needs reconciliation" : trade.status}</p>
      <dl className="review-results">
        <div><dt>Net realized</dt><dd>{trade.net_realized_usd === null ? "Unavailable" : usd.format(Number(trade.net_realized_usd))}</dd></div>
        <div><dt>Planned risk</dt><dd>{trade.planned_risk_usd === null ? "Unavailable" : usd.format(Number(trade.planned_risk_usd))}</dd></div>
        <div><dt>Realized R</dt><dd>{trade.realized_r === null ? "Unavailable" : `${ratio.format(Number(trade.realized_r))} R`}</dd></div>
      </dl>
      <details><summary>Trade timeline</summary><ol className="review-timeline">
        {trade.timeline.map((event) => <li key={event.id}>
          <strong>{event.label}</strong>
          {event.at ? <time dateTime={event.at}>{new Date(event.at).toLocaleString()}</time> : <span>Time not recorded</span>}
          {event.detail && <p>{event.detail}</p>}
        </li>)}
      </ol></details>
    </article>)}
  </section>;
}
