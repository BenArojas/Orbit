import { useId, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { usePaperBrokerConnection } from "@/hooks/usePaperBrokerConnection";
import type { BrokerPort } from "@/types/brokerConnection";

const brokerApps: Record<BrokerPort, { app: string; mode: "Paper" | "Live"; label: string }> = {
  4002: { app: "IB Gateway", mode: "Paper", label: "IB Gateway · Paper (4002)" },
  7497: { app: "TWS", mode: "Paper", label: "TWS · Paper (7497)" },
  4001: { app: "IB Gateway", mode: "Live", label: "IB Gateway · Live (4001)" },
  7496: { app: "TWS", mode: "Live", label: "TWS · Live (7496)" },
};
const isBrokerPort = (port: number | null | undefined): port is BrokerPort =>
  port === 4002 || port === 7497 || port === 4001 || port === 7496;

function connectionLabel(connection: ReturnType<typeof usePaperBrokerConnection>) {
  const { sidecar, status, connect, disconnect } = connection;
  if (sidecar.status === "error") return "Orbit backend unavailable";
  if (sidecar.status === "starting") return "Starting Orbit backend…";
  if (connect.isPending || status.data?.adapter_state === "connecting") return "Connecting…";
  if (disconnect.isPending) return "Disconnecting…";
  if (status.isError) return "Connection status unavailable";
  if (status.isPending) return "Checking connection…";
  if (status.data?.connected) return "Connected";
  if (connect.isError || status.data?.adapter_state === "error") return "Connection failed";
  return "Disconnected";
}

export function PaperBrokerConnection() {
  const id = useId();
  const connection = usePaperBrokerConnection();
  const { sidecar, status, connect, disconnect } = connection;
  const [port, setPort] = useState<BrokerPort>(4002);
  const broker = status.data;
  const label = connectionLabel(connection);
  const connected = sidecar.status === "ready" && broker?.connected === true;
  const connectedPort = connected ? broker?.connected_port : undefined;
  const failed = label === "Connection failed";
  const busy = sidecar.status !== "ready" || status.isPending || connect.isPending || disconnect.isPending || broker?.adapter_state === "connecting";
  const attemptPort = connect.variables;
  const recovery = attemptPort
    ? `Check that ${brokerApps[attemptPort].app} is open with API access enabled and the ${brokerApps[attemptPort].mode.toLowerCase()} port set to ${attemptPort}.`
    : "Check that your broker app is open and its API port matches Connection details.";
  const error = sidecar.error ?? disconnect.error?.message ?? (failed ? recovery : null);
  const connectedInfo = isBrokerPort(connectedPort) ? brokerApps[connectedPort] : null;
  const description = connected
    ? connectedInfo ? `${connectedInfo.app} · ${connectedInfo.mode} account` : "Interactive Brokers"
    : broker?.api_server_available ? "Broker app detected. Choose Paper or Live to connect."
      : "Open TWS or IB Gateway and sign in to your paper or live account.";
  return <section id="paper-broker" className="foundation-card settings-card broker-settings" data-agent-hidden aria-labelledby={id}>
    <h2 id={id}>Broker connection</h2>
    <div className="broker-settings-row">
      <div role="status"><strong className="broker-state" data-state={connected && !status.isError ? "connected" : failed || sidecar.status === "error" ? "error" : "idle"}>{label}</strong><p>{description}</p></div>
      <div className="broker-settings-actions">
        {!connected && <label>Broker app<select value={port} disabled={busy} onChange={(event) => {
          const next = Number(event.target.value);
          setPort(isBrokerPort(next) ? next : 4002);
          connect.reset();
        }}>
          {(Object.entries(brokerApps) as [string, { label: string }][]).map(([value, info]) => (
            <option key={value} value={value}>{info.label}</option>
          ))}
        </select></label>}
        <Button type="button" className={connected ? undefined : "broker-connect-button"} disabled={busy} onClick={() => {
          if (connected) { if (isBrokerPort(connectedPort)) setPort(connectedPort); disconnect.mutate(); }
          else connect.mutate(port);
        }}>{connected ? "Disconnect" : failed ? "Retry connection" : "Connect"}</Button>
      </div>
    </div>
    {error && <p className="broker-error" role="alert">{error}</p>}
    <details className="broker-settings-details"><summary>Connection details</summary>
      {connected ? <p>API port {connectedPort ?? "unavailable"}</p> : <p>{brokerApps[port].app} · {brokerApps[port].mode} API port {port}</p>}
      <p>In your broker app, enable API access and match the API port above. Paper ports require a DU account; live ports require a U account.</p>
      {connect.error && <p>{connect.error.message}</p>}
      {status.error && <p>{status.error.message}</p>}
    </details>
  </section>;
}
