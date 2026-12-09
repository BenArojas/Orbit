import { Link } from "react-router-dom";
import type { BrokerStatus } from "@/types/brokerConnection";
import type { LiveSnapshot } from "../live/api";

const etTime = new Intl.DateTimeFormat("en-US", {
  month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/New_York",
});
const maxCurrentSnapshotAgeMs = 15_000;

function accountSnapshotLabel(connected: boolean, snapshot: LiveSnapshot | undefined, live: boolean, now: number): string {
  if (!snapshot) return "Account data unavailable";
  const time = new Date(snapshot.checked_at);
  if (!Number.isFinite(+time)) return "Account freshness unavailable";
  const timestamp = `${etTime.format(time)} ET`;
  if (!connected || now - time.getTime() > maxCurrentSnapshotAgeMs) {
    return `Cached ${live ? "live " : ""}account snapshot · ${timestamp}`;
  }
  return snapshot.account_summary.freshness === "fresh" ? `Account snapshot checked ${timestamp}`
    : `Account freshness unavailable · Last checked ${timestamp}`;
}

function connectionLabel(connection: BrokerStatus | undefined, unavailable: boolean): string {
  if (connection?.connected) return "IBKR connected";
  if (unavailable || connection?.adapter_state === "error") return "IBKR status unavailable";
  if (!connection) return "Checking IBKR connection…";
  if (connection.adapter_state === "connecting") return "Connecting to IBKR…";
  return "IBKR disconnected";
}

export function PaperWorkspaceNotice({ connection, statusUnavailable, snapshot, snapshotIsLive = false, observedAt }: {
  connection: BrokerStatus | undefined;
  statusUnavailable: boolean;
  snapshot: LiveSnapshot | undefined;
  snapshotIsLive?: boolean;
  observedAt?: number;
}) {
  const connected = connection?.connected === true;
  return <div className="foundation-notice foundation-paper-notice" data-mode="paper">
    <strong>Paper workspace</strong>
    <span className="foundation-broker-state" data-connected={connected}>{connectionLabel(connection, statusUnavailable)}</span>
    <span>{accountSnapshotLabel(connected, snapshot, snapshotIsLive, observedAt || Date.now())}</span>
    {!connected && <Link to="/settings#paper-broker">Broker settings</Link>}
  </div>;
}
