from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import re
from datetime import date as date_, datetime, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from typing import TYPE_CHECKING, Literal

from fastapi import WebSocket
from ib_async import IB, Contract, Fill, Order, PnLSingle, PriceCondition, TimeCondition, Trade
from starlette.websockets import WebSocketState

from models.broker_connection import BrokerAdapterState, BrokerStatus, ReconciliationSummary
from exceptions import IBKRConnectionError, IBKRRequestError
from services.market_data_quality import quote_quality

from models.tws_execution_assistant import (
    BarSnapshot,
    LIVE_PORTS,
    MarketDataType,
    OrderSnapshot,
    PAPER_PORTS,
    PositionSnapshot,
    QuoteSnapshot,
    ReconciliationSnapshot,
    TwsAdvancedReject,
    TwsBarUpdateEvent,
    TwsDepthLevel,
    TwsDepthUpdateEvent,
    TwsFillEvent,
    TwsQuoteStreamEvent,
    TwsReconChangedEvent,
    TwsStreamStatusEvent,
    TwsStreamSubscribeRequest,
)

from services.tws_reconnect_log import record_reconnected_positions, utc_timestamp
from services.tws_errors import (
    TwsPlaceOrderGuardError, TwsAdvancedRejectError,
    EngineSubmissionInterruptedError, _advanced_reject_from_raw,
)
from services.tws_field_values import (
    _IBKR_UNSET, LIVE_ACCOUNT_PATTERN, PAPER_ACCOUNT_PATTERN, _MDT_MAP, _EXPECTED_MDT_ERRORS,
    _ib_log, _EXPECTED_MDT_PATTERN, _SuppressExpectedMdtWarnings,
    _quote_val, _lmt_price, _nan_to_none, _order_stop_price,
    _order_parent_id, _order_oca_group, _order_ref,
)

from services.tws_stream_hub import TwsStreamHub
from services.tws_history_cache import TwsHistoryCache
from services.tws_market_reads import TwsMarketReads
from services.tws_engine_orders import TwsEngineOrders
from services.tws_quote_pool import TwsQuotePool
from services.tws_account_cache import TwsAccountCache
from services.tws_request_coalescer import TwsRequestCoalescer
from services.plan_ledger_cache import PlanLedgerCache
from services.discovery_budget import DiscoveryBudget
from services.discovery_evidence import DiscoveryEvidenceService
from services.tws_market_scanner import TwsMarketScanner
from services.tws_catalysts import TwsCatalysts

log = logging.getLogger(__name__)


class TwsBrokerAdapter:
    """Owns the ib_async IB connection. No ib_async types may leak beyond this class."""

    def __init__(self) -> None:
        self._init_state()
        self._wire_ib_events()

    def _init_state(self) -> None:
        self._ib = IB()
        self._state: BrokerAdapterState = "not_initialized"
        self._client_id: int = 1
        self._last_host: str = "127.0.0.1"
        self._connected_port: int | None = None
        self._connection_id: str | None = None
        self._kill_switch_active: bool = False
        self._stream_subscriptions: dict[WebSocket, dict[int, set[str]]] = {}
        self._quote_streams: dict[int, dict[str, object]] = {}
        self._bar_streams: dict[tuple[int, str], dict[str, object]] = {}
        self._depth_streams: dict[int, dict[str, object]] = {}
        self._recon_changed_task: asyncio.Task | None = None
        self._pnl_singles: dict[int, PnLSingle] = {}
        self._pnl_retried: set[int] = set()
        self._data_semaphore = asyncio.Semaphore(4)
        self._entry_account_lock = asyncio.Lock()
        self._storage = None
        self._storage_tasks: set[asyncio.Task] = set()
        self._storage_error: str | None = None
        self._contract_metadata_cache: dict[int, dict] = {}
        self._option_params_cache: dict[int, list[dict]] = {}
        self._history_cache = TwsHistoryCache()
        self._reconciling = False

        self._quote_pool = TwsQuotePool(self)
        self._account_cache = TwsAccountCache(self)
        self._coalescer = TwsRequestCoalescer()
        self._ledger_cache = PlanLedgerCache()
        self._streams = TwsStreamHub(self)
        self._reads = TwsMarketReads(self)
        self._engine_orders = TwsEngineOrders(self)
        self._market_scanner = TwsMarketScanner(self)
        self._discovery_budget = DiscoveryBudget()
        self._discovery_evidence = DiscoveryEvidenceService(self)
        self._catalysts = TwsCatalysts(self)

    def _make_recon_changed_handler(self):
        def _on_recon_changed(*_args: object) -> None:
            if self._recon_changed_task is not None and not self._recon_changed_task.done():
                return
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            self._recon_changed_task = loop.create_task(self._debounced_recon_broadcast())

        return _on_recon_changed

    def _make_exec_details_handler(self):
        def _on_exec_details(trade: Trade, fill: Fill) -> None:
            self._ledger_cache.invalidate()
            self._account_cache.mark_stale()
            self._queue_fill_storage(fill)
            # connectAsync's sync replays today's executions through this same
            # event before _state flips to "connected" — suppress those, or
            # every reconnect toasts the whole day's fills again.
            if self._state != "connected" or self._reconciling:
                return
            side = "BUY" if fill.execution.side == "BOT" else "SELL"
            event = TwsFillEvent(
                conid=fill.contract.conId,
                symbol=fill.contract.symbol,
                side=side,
                quantity=fill.execution.shares,
                price=fill.execution.price,
                order_ref=trade.order.orderRef or None,
            )
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(self._broadcast_fill(event))

        return _on_exec_details

    def _wire_ib_events(self) -> None:
        async def _on_connected(*_args: object) -> None:
            await self._broadcast_stream_status(True)

        async def _on_disconnected(*_args: object) -> None:
            await self._broadcast_stream_status(False)
            self._clear_stream_registry()
            self._pnl_singles.clear()
            self._pnl_retried.clear()
            self._contract_metadata_cache.clear()
            self._option_params_cache.clear()
            self._history_cache.clear()
            self._quote_pool.reset()
            self._market_scanner.cancel_all()
            self._discovery_budget.invalidate()
            self._discovery_evidence.reset()
            self._account_cache.stop()
            self._coalescer.reset()
            self._ledger_cache.invalidate()

        def _on_pacing_error(_req_id: int, code: int, *_args: object) -> None:
            if code != 162:
                return
            message = str(_args[0]).lower() if _args else ""
            if "scanner subscription cancelled" not in message and "historical data query cancelled" not in message:
                self._coalescer.record_pacing_warning()

        self._stream_connected_handler = _on_connected
        self._stream_disconnected_handler = _on_disconnected
        self._pacing_error_handler = _on_pacing_error
        self._recon_changed_handler = self._make_recon_changed_handler()
        self._exec_details_handler = self._make_exec_details_handler()
        self._ib.connectedEvent += self._stream_connected_handler
        self._ib.disconnectedEvent += self._stream_disconnected_handler
        self._ib.errorEvent += self._pacing_error_handler
        self._ib.errorEvent += self._reads.on_pnl_error
        self._ib.orderStatusEvent += self._recon_changed_handler
        self._ib.execDetailsEvent += self._recon_changed_handler
        self._ib.execDetailsEvent += self._exec_details_handler
        self._ib.positionEvent += self._recon_changed_handler
        self._ib.commissionReportEvent += self._on_commission
        # openOrderEvent covers modifies made in the TWS UI itself — those
        # update the order in place without a field-changed orderStatus.
        self._ib.openOrderEvent += self._recon_changed_handler


    async def connect(self, host: str, port: int, client_id: int) -> None:
        # Kept in the signature for old callers; the sidecar owns the ID.
        client_id = 1
        self._state = "connecting"
        self._client_id = client_id
        self._last_host = host
        self._connected_port = None
        self._connection_id = None
        self._reconciling = True
        try:
            await self._ib.connectAsync(host, port, clientId=client_id, timeout=10)
            positions, _ = await asyncio.gather(
                self._ib.reqPositionsAsync(),
                self._ib.reqAllOpenOrdersAsync(),
            )
            observed_at = utc_timestamp()
            self._connected_port = port
            self._connection_id = uuid4().hex
            self._discovery_budget.invalidate(self._connection_id)
            self._discovery_evidence.reset()
            self._state = "connected"
            await self._quote_pool.probe_entitlement()
            account = self.connected_account_id()
            if account:
                await self._account_cache.start(account)
            if self._storage is not None:
                fills = await self._ib.reqExecutionsAsync()
                for fill in fills:
                    self._queue_fill_storage(fill)
                    self._on_commission(None, fill, fill.commissionReport)
                await self.flush_storage()
                if positions is not None and self._storage_error is None:
                    await record_reconnected_positions(self, positions, observed_at)
        except (ConnectionRefusedError, asyncio.TimeoutError, OSError, RuntimeError) as exc:
            # ponytail: covers the known ib_async connect-time exceptions; client-ID
            # conflict arrives as an error callback, not an exception — it surfaces
            # as a dropped connection visible on the next status poll.
            log.warning("TWS connect failed (%s:%s cid=%s): %s", host, port, client_id, exc)
            self._state = "error"
        finally:
            self._reconciling = False

    def _classify_entitlement(
        self, market_data_type_code: int | None, error_code: int | None,
    ) -> tuple[MarketDataType, str | None]:
        """Map IBKR market-data signals to Orbit entitlement state."""
        if error_code == 10089:
            return (
                "unavailable",
                "API market data subscription required; delayed market data may be available.",
            )
        if error_code == 10090:
            return (
                "partial",
                "Partial market data subscription — some fields may be missing.",
            )
        if error_code == 10197:
            return (
                "unavailable",
                "Another IBKR session (TWS, mobile, or web) is holding this account's "
                "market data — log out other sessions to restore data here.",
            )
        return _MDT_MAP.get(market_data_type_code or 0, "unknown"), None

    async def disconnect(self) -> None:
        if self._state == "not_initialized":
            return
        self._account_cache.stop()
        self._quote_pool.reset()
        self._coalescer.reset()
        self._market_scanner.cancel_all()
        self._discovery_budget.invalidate()
        self._discovery_evidence.reset()
        self._ledger_cache.invalidate()
        if self._ib.isConnected():
            for conid, pnl in list(self._pnl_singles.items()):
                try:
                    self._ib.cancelPnLSingle(pnl.account, "", conid)
                except (RuntimeError, OSError):
                    log.warning("Daily P&L subscription cleanup failed during disconnect")
            self._ib.disconnect()
        self._pnl_singles.clear()
        self._pnl_retried.clear()
        self._state = "disconnected"

    def is_connected(self) -> bool:
        return self._state == "connected" and self._ib.isConnected()

    def is_paper_port(self) -> bool:
        """Fail-closed paper gate: True only for ports 4002 and 7497."""
        return self._connected_port in PAPER_PORTS

    def is_live_port(self) -> bool:
        """Fail-closed live gate: True only for ports 4001 and 7496."""
        return self._connected_port in LIVE_PORTS

    def account_mode(self) -> str:
        """Return verified 'paper' or 'live' only when port and single account prefix agree."""
        if not self.is_connected():
            return "unknown"
        account = self.connected_account_id()
        if not account:
            return "unknown"
        if self.is_paper_port() and PAPER_ACCOUNT_PATTERN.fullmatch(account):
            return "paper"
        if self.is_live_port() and LIVE_ACCOUNT_PATTERN.fullmatch(account):
            return "live"
        return "unknown"

    def is_kill_switch_active(self) -> bool:
        return self._kill_switch_active

    def connected_host(self) -> str:
        return self._last_host

    def connected_port(self) -> int | None:
        return self._connected_port

    def connected_account_id(self) -> str | None:
        if not self.is_connected():
            return None
        managed = getattr(self._ib, "managedAccounts", None)
        accounts = managed() if callable(managed) else []
        return accounts[0] if len(accounts) == 1 else None

    def assert_paper_identity(self) -> str:
        """Use fresh broker identity, not the UI, port alone, or a cached snapshot."""
        if not self.is_connected():
            raise TwsPlaceOrderGuardError("not_connected")
        if not self.is_paper_port():
            raise TwsPlaceOrderGuardError("not_paper_port")
        account = self.connected_account_id()
        if not account or not PAPER_ACCOUNT_PATTERN.fullmatch(account):
            raise TwsPlaceOrderGuardError("not_paper_account")
        return account

    def assert_trading_identity(self) -> str:
        """Verify fresh single-account identity matching either paper (4002/7497+DU) or live (4001/7496+U)."""
        if not self.is_connected():
            raise TwsPlaceOrderGuardError("not_connected")
        account = self.connected_account_id()
        if self.is_paper_port():
            if not account or not PAPER_ACCOUNT_PATTERN.fullmatch(account):
                raise TwsPlaceOrderGuardError("not_paper_account")
            return account
        if self.is_live_port():
            if not account or not LIVE_ACCOUNT_PATTERN.fullmatch(account):
                raise TwsPlaceOrderGuardError("not_live_account")
            return account
        raise TwsPlaceOrderGuardError("unsupported_broker_port")

    def paper_identity_evidence(self) -> dict:
        """Diagnostic shape only, never account identifiers."""
        connected = self.is_connected()
        accounts = self._ib.managedAccounts() if connected else []
        return {
            "connected": connected, "paper_port": self.is_paper_port(),
            "account_count": len(accounts),
            "matching_du_account_count": sum(bool(PAPER_ACCOUNT_PATTERN.fullmatch(a)) for a in accounts),
            "single_paper_account": len(accounts) == 1 and bool(PAPER_ACCOUNT_PATTERN.fullmatch(accounts[0])),
        }

    def stream_socket_is_open(self, websocket: WebSocket) -> bool:
        return (
            websocket.client_state == WebSocketState.CONNECTED
            and websocket.application_state == WebSocketState.CONNECTED
        )

    def _stream_channel_key(self, req: TwsStreamSubscribeRequest) -> str:
        return self._streams._stream_channel_key(req)


    def _stream_has_other_holder(self, websocket: WebSocket, conid: int, channel_key: str) -> bool:
        return self._streams._stream_has_other_holder(websocket, conid, channel_key)


    def stream_register_socket(self, websocket: WebSocket) -> None:
        return self._streams.stream_register_socket(websocket)


    async def stream_subscribe(self, websocket: WebSocket, req: TwsStreamSubscribeRequest) -> None:
        return await self._streams.stream_subscribe(websocket, req)


    async def stream_unsubscribe(self, websocket: WebSocket, req: TwsStreamSubscribeRequest) -> None:
        return await self._streams.stream_unsubscribe(websocket, req)


    def stream_cleanup(self, websocket: WebSocket) -> None:
        return self._streams.stream_cleanup(websocket)


    def _clear_stream_registry(self) -> None:
        return self._streams._clear_stream_registry()


    def _remove_stream_ownership(self, websocket: WebSocket, conid: int, channel_key: str) -> None:
        return self._streams._remove_stream_ownership(websocket, conid, channel_key)


    def _quote_event_payload(
        self, conid: int, ticker: object, captured_errors: list[int],
    ) -> TwsQuoteStreamEvent:
        return self._streams._quote_event_payload(conid, ticker, captured_errors)


    async def _broadcast_quote_event(self, conid: int) -> None:
        return await self._streams._broadcast_quote_event(conid)


    async def subscribe_quote(self, websocket: WebSocket, conid: int) -> None:
        return await self._streams.subscribe_quote(websocket, conid)

    def watch_quotes(self, conid: int, *, contract_info: dict):
        return self._streams.watch_quotes(conid, contract_info=contract_info)


    def unsubscribe_quote(self, websocket: WebSocket, conid: int) -> None:
        return self._streams.unsubscribe_quote(websocket, conid)


    async def _broadcast_bar_event(self, conid: int, timeframe: str) -> None:
        return await self._streams._broadcast_bar_event(conid, timeframe)


    async def subscribe_bars(self, websocket: WebSocket, conid: int, timeframe: str) -> None:
        return await self._streams.subscribe_bars(websocket, conid, timeframe)


    def unsubscribe_bars(self, websocket: WebSocket, conid: int, timeframe: str) -> None:
        return self._streams.unsubscribe_bars(websocket, conid, timeframe)


    def _depth_event_payload(
        self, conid: int, ticker: object, error_msg: str | None,
    ) -> TwsDepthUpdateEvent:
        return self._streams._depth_event_payload(conid, ticker, error_msg)


    async def _broadcast_depth_event(self, conid: int) -> None:
        return await self._streams._broadcast_depth_event(conid)


    async def subscribe_depth(self, websocket: WebSocket, conid: int) -> None:
        return await self._streams.subscribe_depth(websocket, conid)


    def unsubscribe_depth(self, websocket: WebSocket, conid: int) -> None:
        return self._streams.unsubscribe_depth(websocket, conid)


    async def _broadcast_stream_status(self, connected: bool) -> None:
        return await self._streams._broadcast_stream_status(connected)


    async def _debounced_recon_broadcast(self) -> None:
        return await self._streams._debounced_recon_broadcast()


    async def _broadcast_recon_changed(self) -> None:
        return await self._streams._broadcast_recon_changed()


    async def _broadcast_fill(self, event: TwsFillEvent) -> None:
        return await self._streams._broadcast_fill(event)


    async def check_api_server(self) -> bool:
        """Return True if the TWS / IB Gateway API socket is TCP-reachable.

        Short-circuits to True when Orbit's adapter is already connected.
        Otherwise probes the last-used host (default 127.0.0.1) on IB Gateway
        paper port 4002 and TWS paper port 7497 with a 0.5 s timeout each.
        No IB API handshake is performed — just a raw TCP connect/close.
        """
        if self.is_connected():
            return True
        for port in (4002, 7497, 4001, 7496):
            try:
                _, writer = await asyncio.wait_for(
                    asyncio.open_connection(self._last_host, port), timeout=0.5
                )
                writer.close()
                await writer.wait_closed()
                return True
            except (OSError, asyncio.TimeoutError):
                continue
        return False

    def get_status(self, api_server_available: bool = False) -> BrokerStatus:
        connected = self._state == "connected" and self._ib.isConnected()
        if connected:
            trades = self._ib.openTrades()
            summary = ReconciliationSummary(
                position_count=len(self._ib.positions()),
                open_order_count=len(trades),
                unmanaged_order_count=sum(1 for t in trades if t.order.clientId != self._client_id),
            )
        else:
            summary = ReconciliationSummary()
        return BrokerStatus(
            connected=connected,
            connected_port=self._connected_port if connected else None,
            connection_id=self._connection_id if connected else None,
            adapter_state=self._state,
            account_mode=self.account_mode(),
            kill_switch_active=self._kill_switch_active,
            reconciliation_summary=summary,
            api_server_available=api_server_available,
        )

    async def get_sec_type(self, conid: int) -> str | None:
        return await self._reads.get_sec_type(conid)


    async def get_quote(self, conid: int, *, contract_info: dict | None = None) -> QuoteSnapshot:
        return await self._reads.get_quote(conid, contract_info=contract_info)


    def get_reconciliation(self) -> ReconciliationSnapshot:
        return self._reads.get_reconciliation()


    def _ensure_order_mutation_allowed(
        self, *, mode: str | None = None, live_policy: object | None = None, reducing: bool = False,
    ) -> str:
        """Enforce verified paper or live single-account identity and D14/D15 risk guards."""
        account = self.assert_trading_identity()
        active_mode = self.account_mode()
        if mode is not None and mode != active_mode:
            raise TwsPlaceOrderGuardError("account_mode_mismatch")
        if self._storage_error is not None and not reducing:
            raise TwsPlaceOrderGuardError("broker_log_unavailable")
        if self._kill_switch_active and not reducing:
            raise TwsPlaceOrderGuardError("kill_switch_active")
        return account

    def _open_trade_by_order_id(self, order_id: int):  # type: ignore[return]
        for trade in self._ib.openTrades():
            if trade.order.orderId == order_id:
                return trade
        return None

    def _require_data_connection(self) -> None:
        if not self.is_connected():
            raise IBKRConnectionError("TWS / IB Gateway is disconnected")

    @staticmethod
    async def _await_data(operation):
        try:
            return await asyncio.wait_for(operation, 15)
        except (OSError, RuntimeError, TimeoutError) as exc:
            raise IBKRConnectionError("TWS data request failed or timed out") from exc

    def attach_storage(self, db) -> None:
        self._storage = db

    def _queue_storage(self, operation) -> None:
        task = asyncio.create_task(operation)
        self._storage_tasks.add(task)
        def finished(done):
            self._storage_tasks.discard(done)
            if not done.cancelled() and done.exception() is not None:
                self._storage_error = "Broker log persistence failed; reconciliation is required."
                log.error("Broker log persistence failed")
        task.add_done_callback(finished)

    def _queue_fill_storage(self, fill) -> None:
        if self._storage is None or not fill.execution.execId:
            return
        execution, contract = fill.execution, fill.contract
        time = execution.time
        payload = {
            "execution_id": execution.execId, "account": execution.acctNumber,
            "conid": contract.conId, "symbol": contract.symbol,
            "sec_type": contract.secType, "currency": contract.currency,
            "multiplier": contract.multiplier or None,
            "strike": contract.strike if contract.secType in ("OPT", "FOP") else None,
            "right": contract.right or None, "expiry": contract.lastTradeDateOrContractMonth or None,
            "quantity": str(execution.shares), "price": str(execution.price),
            "side": execution.side, "order_id": execution.orderId, "perm_id": execution.permId,
            "order_ref": execution.orderRef or None,
            "executed_at": time.astimezone(timezone.utc).isoformat()
            if time is not None and time.tzinfo is not None else None,
        }
        self._queue_storage(self._storage.record_broker_execution(execution.execId, payload))

    def _on_commission(self, trade, fill, report) -> None:
        self._ledger_cache.invalidate()
        if self._storage is None or not report.execId:
            return
        commission = _quote_val(report.commission)
        self._queue_storage(self._storage.record_broker_commission(report.execId, {
            "amount": str(commission) if commission is not None else None,
            "currency": report.currency or None,
            "realized_pnl": _quote_val(report.realizedPNL),
        }))

    async def flush_storage(self) -> None:
        if self._storage_tasks:
            await asyncio.gather(*list(self._storage_tasks), return_exceptions=True)

    async def entry_account_snapshot(self) -> dict:
        reads = getattr(self, "_reads", None) or TwsMarketReads(self)
        return await reads.entry_account_snapshot()


    async def data_account(self) -> dict:
        return await self._reads.data_account()


    async def option_parameters(self, underlying_conid: int) -> list[dict]:
        return await self._reads.option_parameters(underlying_conid)


    async def option_contracts(
        self, underlying_conid: int, expiration: str, strike: float, right: str
    ) -> list[dict]:
        return await self._reads.option_contracts(underlying_conid, expiration, strike, right)


    @staticmethod
    def _contract_metadata(detail: object) -> dict:
        return TwsMarketReads._contract_metadata(detail)


    async def contract_metadata(self, conid: int) -> dict:
        return await self._reads.contract_metadata(conid)


    async def _sector_etf_overrides(self) -> dict[str, str]:
        return await self._reads._sector_etf_overrides()


    async def resolve_us_stock(self, symbol: str) -> dict | None:
        resolver = getattr(self._reads, "resolve_us_stock", None)
        return await resolver(symbol) if callable(resolver) else None

    async def resolve_us_index(self, symbol: str) -> dict | None:
        from services.tws_index_contracts import resolve_us_index
        return await resolve_us_index(self, symbol)

    async def preview_what_if(self, *, conid: int, metadata: dict, legs: list[dict]):
        from services.tws_whatif import preview_what_if
        return await preview_what_if(self, conid=conid, metadata=metadata, legs=legs)

    async def search_contract_metadata(self, symbol: str, sec_type: str = "") -> list[dict]:
        return await self._reads.search_contract_metadata(symbol, sec_type)


    async def historical_data(
        self, conid: int, *, duration: str, bar_size: str, include_earliest: bool = True
    ) -> dict:
        return await self._reads.historical_data(
            conid, duration=duration, bar_size=bar_size, include_earliest=include_earliest
        )


    def watch_chart_bars(self, conid: int, *, duration: str, bar_size: str):
        return self._reads.watch_chart_bars(conid, duration=duration, bar_size=bar_size)

    async def extended_intraday_bars(self, conid: int) -> dict:
        return await self._reads.extended_intraday_bars(conid)


    async def _earliest_data_at(self, contract: Contract) -> datetime | None:
        return await self._reads._earliest_data_at(contract)


    async def refresh_open_orders(self) -> None:
        return await self._reads.refresh_open_orders()


    async def submit_engine_package(
        self, *, conid: int, metadata: dict, legs: list[dict],
    ) -> list[dict]:
        return await self._engine_orders.submit_engine_package(conid=conid, metadata=metadata, legs=legs)


    def cancel_engine_order(self, order_id: int, *, expected_order_ref: str) -> dict:
        return self._engine_orders.cancel_engine_order(order_id, expected_order_ref=expected_order_ref)


    def modify_engine_stop(
        self, order_id: int, *, expected_order_ref: str, new_stop: float, reducing: bool,
    ) -> dict:
        return self._engine_orders.modify_engine_stop(order_id, expected_order_ref=expected_order_ref, new_stop=new_stop, reducing=reducing)

    def modify_engine_stop_quantity(
        self, order_id: int, *, expected_order_ref: str, new_quantity: float,
    ) -> dict:
        return self._engine_orders.modify_engine_stop_quantity(order_id, expected_order_ref=expected_order_ref, new_quantity=new_quantity)

    def modify_engine_stop_trailing(
        self,
        order_id: int,
        *,
        expected_order_ref: str,
        order_type: str,
        trail_amount: float | None,
        trail_percent: float | None,
        limit_offset: float | None,
    ) -> dict:
        return self._engine_orders.modify_engine_stop_trailing(
            order_id,
            expected_order_ref=expected_order_ref,
            order_type=order_type,
            trail_amount=trail_amount,
            trail_percent=trail_percent,
            limit_offset=limit_offset,
        )


    async def exit_engine_position(
        self, *, conid: int, metadata: dict, quantity: float, order_ref: str, cancel_order_ids: list[int], action: str = "SELL",
    ) -> dict:
        return await self._engine_orders.exit_engine_position(conid=conid, metadata=metadata, quantity=quantity, order_ref=order_ref, cancel_order_ids=cancel_order_ids, action=action)


    async def managed_option_exit_exchange(self, expected_account: str, contract_ids: list[int]) -> str:
        from services.tws_bag_orders import managed_option_exit_exchange
        return await managed_option_exit_exchange(self, expected_account, contract_ids)

    async def submit_managed_option_exit(self, record: dict, expected_account: str):
        return await self._engine_orders.submit_managed_option_exit(record, expected_account)

    async def managed_option_exit_observation(self, record: dict, expected_account: str):
        return await self._engine_orders.managed_option_exit_observation(record, expected_account)

    def cancel_managed_option_exit(self, record: dict, expected_account: str, order_id: int) -> None:
        self._engine_orders.cancel_managed_option_exit(record, expected_account, order_id)

    def protect_holding_stop(self, *, conid: int, metadata: dict, quantity: float, stop_price: float) -> dict:
        return self._engine_orders.protect_holding_stop(conid=conid, metadata=metadata, quantity=quantity, stop_price=stop_price)


    def cancel_working_order(self, order_id: int, *, reducing: bool) -> dict:
        return self._engine_orders.cancel_working_order(order_id, reducing=reducing)

    def working_order_status(self, order_id: int) -> str | None:
        return self._engine_orders.working_order_status(order_id)
