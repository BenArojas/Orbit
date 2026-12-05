import { Button } from "@ui-sdk/react/button";
import type { DisciplineTag, TradeStory } from "@/types/review";
import { TermHint } from "../../components/TermHint";
import { activityTime } from "../reviewActivity";
import { ReviewDisclosure } from "./ReviewDisclosure";
import { TradeJournalEditor } from "./TradeJournalEditor";

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const ratio = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 });
const riskValue = (usdValue: string | null | undefined) => usdValue == null ? "Unavailable" : usd.format(Number(usdValue));

const DISCIPLINE_LABEL: Record<DisciplineTag, string> = {
  followed_plan: "Followed plan",
  widened_stop: "Widened stop",
  early_exit: "Early exit",
  widened_and_early: "Widened stop + early exit",
  open: "Open",
};

function formatSlippage(trade: TradeStory): string {
  const eq = trade.execution_quality;
  if (!eq || eq.slippage_cents === null) return "Unavailable";
  const c = Number(eq.slippage_cents);
  const sign = c > 0 ? "+" : "";
  const rPart = eq.slippage_r !== null ? ` (${Number(eq.slippage_r) > 0 ? "+" : ""}${eq.slippage_r} R)` : "";
  return `${sign}${c.toFixed(1)}c${rPart}`;
}

function formatExcursion(usdVal: string | null | undefined, rVal: string | null | undefined): string {
  if (usdVal == null) return "Unavailable";
  return `${usd.format(Number(usdVal))}${rVal != null ? ` (${rVal} R)` : ""}`;
}

function TradeStoryRow({ trade, onReplay }: { trade: TradeStory; onReplay?: (planId: string) => void }) {
  const symbol = trade.symbol ?? `Contract ${trade.conid}`;
  const status = trade.status === "unresolved" ? "Needs reconciliation" : trade.status === "closed" ? "Closed" : "Open";
  const r = trade.realized_r === null ? null : `${ratio.format(Number(trade.realized_r))} R`;
  const kindLabel = trade.instrument === "option_spread" ? "Spread" : trade.instrument === "option" ? "Option" : "Stock";
  const discipline = trade.discipline ? DISCIPLINE_LABEL[trade.discipline] : status;

  return <article aria-label={`${symbol} · ${kindLabel}`}>
    <ReviewDisclosure action="Trade timeline" summary={<>
      <strong>{symbol}</strong><span>{trade.playbook} · {discipline}</span>
      <span>{r ?? status}</span><span>{trade.closed_at ? activityTime(trade.closed_at, true) + " ET" : "—"}</span>
    </>}>
      <dl className="review-results">
        <div><dt>Net realized</dt><dd>{riskValue(trade.net_realized_usd)}</dd></div>
        <div><dt>Planned risk</dt><dd>{riskValue(trade.planned_risk_usd)}</dd></div>
        <div><dt>Realized R</dt><dd>{r ?? "Unavailable"}</dd></div>
        <div><dt><TermHint term="entry_slippage" /></dt><dd>{formatSlippage(trade)}</dd></div>
        <div><dt><TermHint term="mae" /></dt><dd>{formatExcursion(trade.excursion?.mae_usd, trade.excursion?.mae_r)}</dd></div>
        <div><dt><TermHint term="mfe" /></dt><dd>{formatExcursion(trade.excursion?.mfe_usd, trade.excursion?.mfe_r)}</dd></div>
      </dl>
      {onReplay && <div className="review-trade-actions">
        <Button type="button" onClick={() => onReplay(trade.plan_id)}>Replay on chart</Button>
      </div>}
      <TradeJournalEditor planId={trade.plan_id} initial={trade.journal} />
      <ol className="review-timeline">{trade.timeline.map((event) => <li key={event.id}>
        <strong>{event.label}</strong>
        {event.at ? <time dateTime={event.at}>{activityTime(event.at, true)} ET</time> : <span>Time not recorded</span>}
        {event.detail && <p>{event.detail}</p>}
      </li>)}</ol>
    </ReviewDisclosure>
  </article>;
}

export function TradeStories({
  trades,
  onReplay,
}: {
  trades: readonly TradeStory[];
  onReplay?: (planId: string) => void;
}) {
  return <section className="foundation-card review-sheet" aria-label="Trade stories">
    <header className="review-sheet-header"><h2>Trade stories</h2><span>{trades.length} {trades.length === 1 ? "story" : "stories"}</span></header>
    {trades.map((trade) => <TradeStoryRow key={trade.plan_id} trade={trade} onReplay={onReplay} />)}
  </section>;
}
