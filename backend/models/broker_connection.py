from typing import Literal

from pydantic import BaseModel, ConfigDict

BrokerAdapterState = Literal["not_initialized", "connecting", "connected", "disconnected", "error"]


class BrokerConnect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    port: Literal[4002, 7497] = 4002


class ReconciliationSummary(BaseModel):
    position_count: int = 0
    open_order_count: int = 0
    unmanaged_order_count: int = 0


class BrokerStatus(BaseModel):
    connected: bool
    connected_port: int | None = None
    adapter_state: BrokerAdapterState
    kill_switch_active: bool
    api_server_available: bool
    reconciliation_summary: ReconciliationSummary
