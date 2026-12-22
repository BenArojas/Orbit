import { useEffect, useReducer } from "react";
import { Link } from "react-router-dom";
import type { BrokerStatus } from "@/types/brokerConnection";
import type { AccountStatus } from "@/types/accountStatus";

const etTime = new Intl.DateTimeFormat("en-US", {
  month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/New_York",
});
const maxCurrentSnapshotAgeMs = 15_000;

function useSnapshotExpiry(checkedAt: string | null | undefined) {
  const [, update] = useReducer((tick: number) => tick + 1, 0);
  useEffect(() => {
    if (!checkedAt) return;
    const remaining = Date.parse(checkedAt) + maxCurrentSnapshotAgeMs + 1 - Date.now();
    if (!(remaining > 0 && remaining <= maxCurrentSnapshotAgeMs + 1)) return;
    const timer = window.setTimeout(update, remaining);
    document.addEventListener("visibilitychange", update);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, [checkedAt]);
}

function accountSnapshotLabel(connected: boolean, snapshot: AccountStatus | undefined, live: boolean, now: number): string {
  if (!snapshot) return "Account data unavailable";
  if (!snapshot.checked_at) return "Account freshness unavailable";
  const time = new Date(snapshot.checked_at);
  if (!Number.isFinite(+time) || +time > now) return "Account freshness unavailable";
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

export function PaperWorkspaceNotice({ connection, statusUnavailable, snapshot, snapshotIsLive = false, observedAt, loading, failed }: {
  connection: BrokerStatus | undefined;
  statusUnavailable: boolean;
  snapshot: AccountStatus | undefined;
  loading?: boolean;
  failed?: boolean;
  snapshotIsLive?: boolean;
  observedAt?: number;
}) {
  const connected = connection?.connected === true;
  const checking = !statusUnavailable && (!connection || connection.adapter_state === "connecting");
  useSnapshotExpiry(observedAt === undefined && connected ? snapshot?.checked_at : null);
  return <div className="foundation-notice foundation-paper-notice" data-mode="paper">
    <strong>Paper workspace</strong>
    <span className="foundation-broker-state" data-connected={connected}>{connectionLabel(connection, statusUnavailable)}</span>
    {(!checking || snapshot) && <span>{connected && !snapshot && loading ? "Checking account data…"
      : accountSnapshotLabel(connected && !failed, snapshot, snapshotIsLive, observedAt ?? Date.now())}</span>}
    {!connected && <Link to="/settings#paper-broker">Broker settings</Link>}
  </div>;
}
