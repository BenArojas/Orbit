export type BrokerPort = 4002 | 7497 | 4001 | 7496;
export type PaperPort = BrokerPort;
export type AccountMode = "paper" | "live" | "unknown";
export type BrokerStatus = {
  connected: boolean; adapter_state: "not_initialized" | "connecting" | "connected" | "disconnected" | "error";
  connected_port?: number | null;
  connection_id?: string | null;
  account_mode?: AccountMode;
  api_server_available: boolean; kill_switch_active: boolean;
  reconciliation_summary: { position_count: number; open_order_count: number; unmanaged_order_count: number };
};
