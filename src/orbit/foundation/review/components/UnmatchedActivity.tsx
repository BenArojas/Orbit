import type { UnmatchedActivity as Activity } from "@/types/review";

export function UnmatchedActivity({ items }: { items: readonly Activity[] }) {
  return <section className="foundation-card" aria-label="Unmatched broker activity">
    <h2>Unmatched broker activity</h2>
    <p>Orbit did not assign these records to a plan or count them in results.</p>
    {!items.length && <p>No unmatched activity recorded.</p>}
    <ul className="review-timeline">{items.map((row) => <li key={`${row.kind}:${row.id}`}>
      <strong>{row.symbol ?? `Contract ${row.conid}`}: {row.kind === "execution" ? "Unmatched fill" : "Unexplained position change"}</strong>
      {row.kind === "execution"
        ? <p>{row.side === "BOT" ? "Buy" : row.side === "SLD" ? "Sell" : "Fill"} {row.quantity} at {row.price} · {row.reason.replace(/_/g, " ")}
          {row.at && <> · <time dateTime={row.at}>{new Date(row.at).toLocaleString()}</time></>}</p>
        : <p>{row.before} → {row.after} ({row.unexplained_delta} unexplained) between{" "}
          <time dateTime={row.observed_from}>{new Date(row.observed_from).toLocaleString()}</time> and{" "}
          <time dateTime={row.observed_to}>{new Date(row.observed_to).toLocaleString()}</time></p>}
    </li>)}</ul>
  </section>;
}
