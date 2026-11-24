import { useEffect } from "react";
import { Button } from "@ui-sdk/react/button";
import type { LiveSnapshot } from "./api";

export function CatchUpCard({ catchUp, close }: {
  catchUp: LiveSnapshot["catch_up"];
  close: () => void;
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.isTrusted && event.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);

  return <section className="foundation-card live-catchup" aria-label="While you were away">
    <div className="live-catchup-head">
      <div>
        <h2>While you were away</h2>
        <p>Reconciled from Orbit&apos;s durable log and IB Gateway snapshots. No pop-ups, no silent matching.</p>
      </div>
      <Button onClick={close}>Got it <kbd>Esc</kbd></Button>
    </div>
    {catchUp.has_unmatched && (
      <div role="alert" className="live-disconnect-banner">
        <strong>Changes outside Orbit&apos;s log detected.</strong>
        {catchUp.unmatched_execution_count > 0 && (
          <p>{catchUp.unmatched_execution_count} broker execution(s) did not match an Orbit plan (for example a fill placed in TWS or while offline). Orbit kept them unmatched and paused new risk until reconciled.</p>
        )}
        {catchUp.unmatched_position_changes.map((chg) => (
          <p key={chg.conid}>{chg.message}</p>
        ))}
      </div>
    )}
    {catchUp.events.length === 0 ? (
      <p>No recorded plan or execution events yet.</p>
    ) : (
      <ul className="live-timeline">
        {catchUp.events.map((ev, index) => (
          <li key={ev.event_id ?? `${ev.kind}-${index}`}>
            <time className="live-mono">{ev.time ? ev.time.slice(11, 16) : "—"}</time>
            <span>{ev.summary}</span>
          </li>
        ))}
      </ul>
    )}
  </section>;
}
