export type PaperPort = 4002 | 7497;
export type BrokerStatus = {
  connected: boolean; adapter_state: "not_initialized" | "connecting" | "connected" | "disconnected" | "error";
  connected_port?: number | null;
  api_server_available: boolean; kill_switch_active: boolean;
  reconciliation_summary: { position_count: number; open_order_count: number; unmanaged_order_count: number };
};
