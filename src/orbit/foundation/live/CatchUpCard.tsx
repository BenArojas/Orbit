import { Button } from "@ui-sdk/react/button";
import { useEscapeToClose } from "./useEscapeToClose";
import type { LiveSnapshot } from "./api";

type CatchUp = LiveSnapshot["catch_up"];

function BrokerCatchUp({ activity, cached }: { activity: CatchUp; cached: boolean }) {
  const count = activity.unmatched_execution_count;
  return <section aria-label="IBKR activity">
    <h3>IBKR activity</h3>
    {count > 0
      ? <p><span className="live-warn-badge">{count} unmatched {count === 1 ? "execution" : "executions"}</span></p>
      : <p><strong>{cached ? "No unmatched executions in this snapshot" : "No unmatched executions reported"}</strong></p>}
    {count > 0 && <p>Orbit found these fills at IBKR and could not match them to an Orbit plan.</p>}
    {activity.unmatched_position_changes.length > 0 && <ul className="live-broker-changes">
      {activity.unmatched_position_changes.map((change) => <li key={change.conid}>{change.message}</li>)}
    </ul>}
  </section>;
}

function OrbitActivityLog({ events }: { events: CatchUp["events"] }) {
  return <section aria-label="Orbit activity log">
    <h3>Orbit activity log</h3>
    <p><strong>{events.length} recorded {events.length === 1 ? "event" : "events"}</strong></p>
    {events.length === 0 ? <p>No Orbit plan or execution events in this catch-up period.</p> : (
      <ul className="live-timeline">
        {events.map((event, index) => (
          <li key={event.event_id ?? `${event.kind}-${index}`}>
            <time className="live-mono" dateTime={event.time ?? undefined}>{event.time?.slice(11, 16) ?? "—"}</time>
            <span>{event.summary}</span>
          </li>
        ))}
      </ul>
    )}
  </section>;
}

export function CatchUpCard({ catchUp, close, cached = false }: { catchUp: CatchUp; close: () => void; cached?: boolean }) {
  useEscapeToClose(close);
  return <section className="foundation-card live-catchup" aria-label="While you were away">
    <div className="live-catchup-head">
      <div>
        <h2>While you were away</h2>
        {cached && <p>Cached reconciliation snapshot</p>}
      </div>
      <Button onClick={close}>Got it <kbd>Esc</kbd></Button>
    </div>
    <div className="live-catchup-activity">
      <BrokerCatchUp activity={catchUp} cached={cached} />
      <OrbitActivityLog events={catchUp.events} />
    </div>
    {catchUp.incomplete && <p role="alert" className="live-catchup-lock">
      {cached ? "New risk was paused in this snapshot." : "New risk is paused until reconciliation completes."}
    </p>}
  </section>;
}
