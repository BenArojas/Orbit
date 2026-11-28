import type { ReviewActivityGroup, ReviewExecution, ReviewPositionChange, UnmatchedActivity as Activity } from "@/types/review";
import { activitySessions, activityTime, fillQuantity } from "../reviewActivity";
import { ReviewDisclosure } from "./ReviewDisclosure";

const price = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 8 });
const fillReason = (reason: string) => reason === "unknown_order_reference" ? "Order reference not linked to an Orbit plan" : reason.replace(/_/g, " ");

function ExecutionTable({ fills, symbol }: { fills: ReviewExecution[]; symbol: string }) {
  return <table className="review-table" aria-label={`${symbol} fills`}>
    <thead><tr><th scope="col">Time (ET)</th><th scope="col">Side</th><th scope="col">Quantity</th><th scope="col">Fill price</th><th scope="col">Reason</th></tr></thead>
    <tbody>{fills.map((fill) => <tr key={fill.id}>
      <td>{fill.at ? <time dateTime={fill.at}>{activityTime(fill.at)}</time> : "—"}</td>
      <td>{fill.side === "BOT" ? "Buy" : fill.side === "SLD" ? "Sell" : fill.side}</td>
      <td className="review-number">{fill.quantity}</td>
      <td className="review-number">{Number.isFinite(Number(fill.price)) ? price.format(Number(fill.price)) : fill.price}</td>
      <td>{fillReason(fill.reason)}</td>
    </tr>)}</tbody>
  </table>;
}

function PositionChanges({ changes }: { changes: ReviewPositionChange[] }) {
  return <ul className="review-timeline">{changes.map((row) => <li key={row.id}>
    <strong>Unexplained position change</strong>
    <p>{row.before} → {row.after} ({row.unexplained_delta} unexplained)</p>
    <p><time dateTime={row.observed_from}>{activityTime(row.observed_from, true)}</time>
      {" – "}<time dateTime={row.observed_to}>{activityTime(row.observed_to, true)}</time> ET</p>
  </li>)}</ul>;
}

function ActivityRow({ group }: { group: ReviewActivityGroup }) {
  const symbol = group.symbol ?? `Contract ${group.conid}`;
  const count = group.fills.length;
  const changes = group.changes.length;
  const bought = fillQuantity(group.fills, "BOT");
  const sold = fillQuantity(group.fills, "SLD");
  const action = [count && `${count} ${count === 1 ? "fill" : "fills"}`, changes && `${changes} ${changes === 1 ? "change" : "changes"}`].filter(Boolean).join(" · ");
  return <ReviewDisclosure action={action} summary={<>
    <strong>{symbol}</strong><span>{count && bought !== null ? `${bought} bought` : "—"}</span>
    <span>{count && sold !== null ? `${sold} sold` : "—"}</span>
    <span className="review-attention">{count ? "Unmatched" : "Needs reconciliation"}</span>
  </>}>
    {count > 0 && <ExecutionTable fills={group.fills} symbol={symbol} />}
    {changes > 0 && <PositionChanges changes={group.changes} />}
  </ReviewDisclosure>;
}

export function UnmatchedActivity({ items }: { items: readonly Activity[] }) {
  const count = items.filter((row) => row.kind === "execution").length;
  const sessions = activitySessions(items);
  const changes = items.length - count;
  const summary = [count > 0 && `${count} ${count === 1 ? "fill" : "fills"}`, changes > 0 && `${changes} position ${changes === 1 ? "change" : "changes"}`].filter(Boolean).join(" · ");
  return <section className="foundation-card review-sheet" aria-label="Broker activity">
    <header className="review-sheet-header"><h2>Broker activity</h2>{summary && <span>{summary}</span>}</header>
    {!items.length && <p className="review-note">No unmatched broker activity recorded.</p>}
    {sessions.map(({ date, label, groups }) => <section className="review-session" key={date || "unknown"}>
      <h3>{label}{date && " · ET"}</h3>
      {groups.map((group) => <ActivityRow key={group.conid} group={group} />)}
    </section>)}
    {!!items.length && <p className="review-note">Playbook results count verified closed Orbit trades with planned risk.</p>}
  </section>;
}
