from typing import Literal

from pydantic import BaseModel, ConfigDict

BrokerAdapterState = Literal["not_initialized", "connecting", "connected", "disconnected", "error"]
BrokerPort = Literal[4002, 7497, 4001, 7496]
AccountMode = Literal["paper", "live", "unknown"]


class BrokerConnect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    port: BrokerPort = 4002


class ReconciliationSummary(BaseModel):
    position_count: int = 0
    open_order_count: int = 0
    unmanaged_order_count: int = 0


class BrokerStatus(BaseModel):
    connected: bool
    connected_port: int | None = None
    connection_id: str | None = None
    adapter_state: BrokerAdapterState
    account_mode: AccountMode = "unknown"
    kill_switch_active: bool
    api_server_available: bool
    reconciliation_summary: ReconciliationSummary
