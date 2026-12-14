"""Read-only broker market and account observations."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date as date_, datetime, timezone

from ib_async import BarDataList, Contract, Stock
from exceptions import IBKRConnectionError, IBKRRequestError
from models.tws_execution_assistant import OrderSnapshot, PositionSnapshot, QuoteSnapshot, ReconciliationSnapshot
from services.market_data_quality import quote_quality
from services.tws_account_scope import verify_trading_identity
from services.tws_history_cache import (
    can_resample_locally,
    completed_session_key,
    fetch_daily_with_sqlite,
    resample_from_daily,
)
from services.tws_errors import TwsPlaceOrderGuardError
from services.tws_field_values import (
    _MDT_MAP, _EXPECTED_MDT_ERRORS, _ib_log, _SuppressExpectedMdtWarnings,
    _quote_val, _lmt_price, _nan_to_none, _order_stop_price,
    _order_parent_id, _order_oca_group, _order_ref,
)
from services.tws_order_packages import derive_package_warnings

log = logging.getLogger("services.tws_broker_adapter")


class TwsMarketReads:
    def __init__(self, adapter) -> None:
        self._a = adapter

    @staticmethod
    def _quote_contract(conid, contract_info):
        from services.tws_index_contracts import build_quote_contract
        return build_quote_contract(conid, contract_info)

    async def _fetch_snapshot_ticker(self, conid, contract):
        # Delayed-frozen first so closed-market snapshots are available
        # even without a live subscription, then live, then delayed.
        # Options never answer a delayed-frozen snapshot (the request just
        # times out), so fall through the types until one returns values.
        tickers = None
        cancelled = True
        for mdt_code in (4, 1, 3):
            self._a._ib.reqMarketDataType(mdt_code)
            try:
                attempt = await asyncio.wait_for(
                    self._a._ib.reqTickersAsync(contract), timeout=5.0
                )
            except (RuntimeError, OSError, asyncio.TimeoutError) as exc:
                log.warning("Quote fetch failed for conid %s (type %s): %r", conid, mdt_code, exc)
                continue
            if not attempt:
                continue
            tickers = attempt
            cancelled = False
            if any(_quote_val(getattr(attempt[0], field, None)) is not None
                   for field in ("last", "close", "bid", "ask")):
                break
            # Nothing under this data type — release the subscription and
            # try the next one.
            self._a._ib.cancelMktData(attempt[0].contract)
            cancelled = True
        return tickers, cancelled

    def _quote_from_ticker(self, t, cancelled):
        # Cancel the subscription immediately — we only wanted a snapshot.
        if not cancelled:
            self._a._ib.cancelMktData(t.contract)
        vals = (
            _quote_val(t.last), _quote_val(t.close), _quote_val(t.open),
            _quote_val(t.high), _quote_val(t.low), _quote_val(t.bid), _quote_val(t.ask),
        )
        # Check data before errors: reqMarketDataType(4) causes IBKR to fire
        # 10089 as an informational warning and then still return delayed data.
        # If the ticker has values, return them regardless of the warning.
        if any(v is not None for v in vals):
            # ponytail: marketDataType may be 0 even when delayed values arrive,
            # giving market_data_type="unknown" and "-" in Session Health while
            # prices are visible. Display-only inconsistency; fix if ib_async
            # reliably populates the field in practice.
            mdt = _MDT_MAP.get(getattr(t, "marketDataType", 0) or 0, "unknown")
            model = getattr(t, "modelGreeks", None)
            return QuoteSnapshot(
                last=vals[0], close=vals[1], open=vals[2], high=vals[3],
                low=vals[4], bid=vals[5], ask=vals[6],
                market_data_type=mdt,
                is_delayed=mdt in ("delayed", "delayed_frozen"),
                **quote_quality(getattr(t, "time", None), mdt, vals[5], vals[6]),
                bid_size=_quote_val(getattr(t, "bidSize", None)),
                ask_size=_quote_val(getattr(t, "askSize", None)),
                volume=_quote_val(getattr(t, "volume", None)),
                greeks={key: _quote_val(getattr(model, key, None))
                        for key in ("delta", "gamma", "theta", "vega", "impliedVol")}
                if model is not None else None,
            )

    def _unavailable_quote(self, t, captured_errors):
        error_code = next((code for code in captured_errors if code in _EXPECTED_MDT_ERRORS), None)
        market_data_type, unavailable_reason = self._a._classify_entitlement(
            getattr(t, "marketDataType", None),
            error_code,
        )
        if error_code is not None:
            return QuoteSnapshot(
                market_data_type=market_data_type,
                is_delayed=False,
                error_code=error_code,
                unavailable_reason=unavailable_reason,
            )

        return QuoteSnapshot(
            market_data_type="unavailable",
            unavailable_reason="Market data unavailable.",
        )

    def on_pnl_error(self, req_id, code, *_args):
        a = self._a
        if code != 102 or not a.is_connected():
            return
        wrapper = a._ib.wrapper
        pnl = wrapper.reqId2PnlSingle.get(req_id)
        if pnl is None or a._pnl_singles.get(pnl.conId) is not pnl:
            return
        key = (pnl.account, pnl.modelCode, pnl.conId)
        if wrapper.pnlSingleKey2ReqId.get(key) != req_id:
            return
        wrapper.pnlSingleKey2ReqId.pop(key)
        wrapper.reqId2PnlSingle.pop(req_id)
        a._pnl_singles.pop(pnl.conId)
        if pnl.conId in a._pnl_retried or a.connected_account_id() != pnl.account:
            return
        if not any(p.account == pnl.account and p.contract.conId == pnl.conId for p in a._ib.positions()):
            return
        a._pnl_retried.add(pnl.conId)
        a._pnl_singles[pnl.conId] = a._ib.reqPnLSingle(*key)

    def _sync_pnl_singles(self, raw_positions, held_conids):
        # Daily P&L: lazy sync-on-recon against reqPnLSingle subscriptions, no
        # dedicated event lifecycle. First read after subscribing is None until
        # the ~1s-later async update lands; the next recon fills it in.
        # ponytail: keyed by conid only — a conid held in two managed accounts
        # collapses to one row/subscription. Single-account logins are the
        # supported case; portfolio() enrichment and the day-P&L strip likewise
        # cover the default account only.
        account_by_conid = {p.contract.conId: p.account for p in raw_positions}
        self._a._pnl_retried.intersection_update(held_conids)
        for conid in held_conids - self._a._pnl_singles.keys() - self._a._pnl_retried:
            self._a._pnl_singles[conid] = self._a._ib.reqPnLSingle(account_by_conid[conid], "", conid)
        for conid in self._a._pnl_singles.keys() - held_conids:
            stale = self._a._pnl_singles.pop(conid)
            self._a._ib.cancelPnLSingle(stale.account, "", conid)

    def _position_snapshot(self, p, portfolio_by_conid):
        conid = p.contract.conId
        item = portfolio_by_conid.get(conid)
        pnl_single = self._a._pnl_singles.get(conid)
        return PositionSnapshot(
            conid=conid,
            symbol=p.contract.symbol,
            position=p.position,
            avg_cost=p.avgCost,
            market_price=_nan_to_none(item.marketPrice) if item else None,
            market_value=_nan_to_none(item.marketValue) if item else None,
            unrealized_pnl=_nan_to_none(item.unrealizedPNL) if item else None,
            realized_pnl=_nan_to_none(item.realizedPNL) if item else None,
            daily_pnl=_nan_to_none(pnl_single.dailyPnL) if pnl_single else None,
            account=p.account,
            currency=p.contract.currency or None,
            sec_type=p.contract.secType or None,
            multiplier=p.contract.multiplier or None,
            strike=p.contract.strike if p.contract.secType in ("OPT", "FOP") else None,
            right=p.contract.right or None,
            expiry=p.contract.lastTradeDateOrContractMonth or None,
        )

    def _order_snapshot(self, t):
        return OrderSnapshot(
            order_id=t.order.orderId,
            conid=t.contract.conId,
            symbol=t.contract.symbol or t.contract.localSymbol or str(t.contract.conId),
            side=t.order.action,
            quantity=float(t.order.totalQuantity),
            order_type=t.order.orderType,
            lmt_price=_lmt_price(t.order.lmtPrice),
            stop_price=_order_stop_price(t.order),
            status=t.orderStatus.status,
            is_unmanaged=t.order.clientId != self._a._client_id,
            parent_id=_order_parent_id(t.order),
            oca_group=_order_oca_group(t.order),
            order_ref=_order_ref(t.order),
        )

    @staticmethod
    def _metadata_sector(industry, category, subcategory):
        sector_text = f"{industry} {category} {subcategory}".lower()
        sector_etf = None
        for words, etf in (
            (("semiconductor",), "SMH"),
            (("technology", "software", "computer"), "XLK"),
            (("financial", "bank", "insurance"), "XLF"),
            (("health", "pharma", "biotech"), "XLV"),
            (("energy", "oil", "gas"), "XLE"),
            (("utilities",), "XLU"),
            (("real estate", "reit"), "XLRE"),
            (("communication", "telecom"), "XLC"),
            (("consumer cyclical", "consumer discretionary"), "XLY"),
            (("consumer defensive", "consumer staples"), "XLP"),
            (("industrial",), "XLI"),
            (("basic material", "materials"), "XLB"),
        ):
            if any(re.search(r"\b" + re.escape(word), sector_text) for word in words):
                sector_etf = etf
                break
        return sector_etf

    async def _history_request(self, contract, duration, bar_size, *, use_rth: bool = True):
        async def _call():
            return await self._a._ib.reqHistoricalDataAsync(
                contract, endDateTime="", durationStr=duration,
                barSizeSetting=bar_size, whatToShow="TRADES", useRTH=use_rth,
                formatDate=2, keepUpToDate=False, timeout=30 if use_rth else 12,
            )
        key = ("raw_hist", contract.conId, duration, bar_size, use_rth)
        return await self._a._coalescer.run(key, _call)

    async def extended_intraday_bars(self, conid: int) -> dict:
        """Display-only 5-min extended-hours TRADES bars for benchmark quotes."""
        self._a._require_data_connection()
        contract = self._quote_contract(conid, await self.contract_metadata(conid))
        async with self._a._data_semaphore:
            raw = await self._history_request(contract, "2 D", "5 mins", use_rth=False)
        return {"data": self._bars_from_history(raw), "source": "tws", "outside_rth": True}

    def _request_chart_bars(self, ib, contract, bars, duration, bar_size):
        pending = ib.wrapper.startReq(bars.reqId, contract, container=bars)
        ib.wrapper.startSubscription(bars.reqId, bars, contract)
        ib.client.reqHistoricalData(bars.reqId, contract, "", duration, bar_size, "TRADES", True, 2, True, [])
        return pending

    async def watch_chart_bars(self, conid: int, *, duration: str, bar_size: str):
        self._a._require_data_connection()
        contract = self._quote_contract(conid, await self.contract_metadata(conid))
        ib = self._a._ib
        bars = BarDataList()
        bars.reqId, bars.contract = ib.client.getReqId(), contract
        queue = asyncio.Queue(maxsize=1)

        def offer(batch):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(batch)

        def disconnected():
            offer(None)

        def on_error(request_id, code, *_args):
            if request_id == bars.reqId and code in {162, 165, 200, 354, 366, 420, 10197}:
                disconnected()
            elif request_id == -1 and code in {1100, 1101}:
                disconnected()

        def on_update(updates, _has_new_bar):
            offer(updates[-4:])

        ib.disconnectedEvent += disconnected
        ib.errorEvent += on_error
        bars.updateEvent += on_update
        try:
            async with self._a._data_semaphore:
                pending = self._request_chart_bars(ib, contract, bars, duration, bar_size)
                await asyncio.wait_for(pending, 15)
            if not bars:
                raise IBKRConnectionError("IBKR returned no chart bars")
            yield self._bars_from_history(bars[-4:])
            while (batch := await queue.get()) is not None:
                yield self._bars_from_history(batch)
        finally:
            bars.updateEvent -= on_update
            ib.disconnectedEvent -= disconnected
            ib.errorEvent -= on_error
            ib.wrapper._endReq(bars.reqId)
            ib.wrapper.endSubscription(bars)
            if ib.isConnected():
                ib.client.cancelHistoricalData(bars.reqId)

    @staticmethod
    def _bars_from_history(raw):
        bars = []
        for bar in raw:
            value = bar.date
            if isinstance(value, datetime):
                if value.tzinfo is None:
                    raise IBKRRequestError(422, "Historical timestamp lacks timezone")
                timestamp = int(value.timestamp())
            elif isinstance(value, date_):
                timestamp = int(datetime(value.year, value.month, value.day, tzinfo=timezone.utc).timestamp())
            else:
                raise IBKRRequestError(422, "Historical timestamp is unavailable")
            bars.append({"t": timestamp * 1000, "o": bar.open, "h": bar.high,
                         "l": bar.low, "c": bar.close, "v": bar.volume})
        return bars

    async def get_sec_type(self, conid: int) -> str | None:
        """Returns IBKR secType for a conid, or None if not connected or not found.

        Calls ib_async directly rather than routing through InstrumentIdentityService,
        which is a Client Portal / SQLite cache pattern and does not apply in TWS mode.
        This is the correct routing for TWS-context instrument lookup (approved decision).
        """
        if not self._a._ib.isConnected():
            return None
        try:
            details = await self._a._ib.reqContractDetailsAsync(Contract(conId=conid))
        except (RuntimeError, OSError) as exc:
            log.warning("Contract lookup failed for conid %s: %s", conid, exc)
            return None
        return details[0].contract.secType if details else None
    async def get_quote(self, conid: int, *, contract_info: dict | None = None) -> QuoteSnapshot:
        """Fetch a best-effort market data snapshot for a conid.

        Requests delayed-frozen data first so closed-market snapshots are
        available even when live bid/ask is absent. Classifies the response
        by IBKR market data type and surfaces error 10089 as a structured
        unavailable result rather than an indistinguishable all-null snapshot.

        Read-only — no streaming subscription persists after this call.
        """
        if not self._a._ib.isConnected():
            return QuoteSnapshot()
        pool = getattr(self._a, "_quote_pool", None)
        if pool is not None and pool.is_active():
            return await pool.get_quote(conid, contract_info=contract_info)

        captured_errors: list[int] = []

        def _on_error(req_id: int, code: int, msg: str, contract: object) -> None:
            if getattr(contract, "conId", None) == conid:
                captured_errors.append(code)

        _mdt_filter = _SuppressExpectedMdtWarnings()
        self._a._ib.errorEvent += _on_error
        _ib_log.addFilter(_mdt_filter)
        try:
            contract = self._quote_contract(conid, contract_info)
            tickers, cancelled = await self._fetch_snapshot_ticker(conid, contract)
            if not tickers:
                return QuoteSnapshot()

            t = tickers[0]
            quote = self._quote_from_ticker(t, cancelled)
            if quote is not None:
                return quote

            return self._unavailable_quote(t, captured_errors)
        finally:
            self._a._ib.errorEvent -= _on_error
            _ib_log.removeFilter(_mdt_filter)
    def get_reconciliation(self) -> ReconciliationSnapshot:
        if not self._a._ib.isConnected():
            return ReconciliationSnapshot()

        raw_positions = self._a._ib.positions()
        held_conids = {p.contract.conId for p in raw_positions}
        portfolio_by_conid = {item.contract.conId: item for item in self._a._ib.portfolio()}

        self._sync_pnl_singles(raw_positions, held_conids)

        positions = [self._position_snapshot(p, portfolio_by_conid) for p in raw_positions]

        open_orders = [self._order_snapshot(t) for t in self._a._ib.openTrades()]

        return ReconciliationSnapshot(
            position_count=len(positions),
            open_order_count=len(open_orders),
            unmanaged_order_count=sum(1 for o in open_orders if o.is_unmanaged),
            positions=positions,
            open_orders=open_orders,
            package_warnings=derive_package_warnings(open_orders, positions),
        )
    async def entry_account_snapshot(self) -> dict:
        """Fresh observed margin fields for entry preflight via persistent push cache."""
        cache = getattr(self._a, "_account_cache", None)
        if cache is not None:
            return await cache.get_snapshot()
        account = verify_trading_identity(self._a)
        async with self._a._entry_account_lock:
            values = {}
            def observed(row):
                if row.account == account and row.tag in {"BuyingPower", "AvailableFunds", "TotalCashValue", "NetLiquidation"}:
                    values[row.tag] = {"value": row.value, "currency": row.currency or None}
            request_id = self._a._ib.client.getReqId()
            future = self._a._ib.wrapper.startReq(request_id)
            self._a._ib.accountSummaryEvent += observed
            try:
                self._a._ib.client.reqAccountSummary(request_id, "All", "BuyingPower,AvailableFunds,TotalCashValue,NetLiquidation")
                await self._a._await_data(future)
                if verify_trading_identity(self._a) != account:
                    raise TwsPlaceOrderGuardError("account_changed")
                return {"summary": values, "summary_freshness": "fresh" if values else "unknown",
                        "received_at": datetime.now(timezone.utc).isoformat()}
            finally:
                self._a._ib.accountSummaryEvent -= observed
                try:
                    self._a._ib.client.cancelAccountSummary(request_id)
                finally:
                    self._a._ib.wrapper._endReq(request_id)
    async def data_account(self) -> dict:
        self._a._require_data_connection()
        account = self._a.connected_account_id()
        if account is None:
            raise IBKRRequestError(422, "Exactly one account is required")
        summary = await self._a._await_data(self._a._ib.accountSummaryAsync(account))
        tags = {row.tag: {"value": row.value, "currency": row.currency or None}
                for row in summary if row.account == account}
        return {
            "account": account, "source": "tws", "summary": tags,
            # D55: FINRA retired day-trade counting and the $25,000 PDT minimum
            # effective 2026-06-04 (Rule 4210 amendment, Notice 26-10). There is
            # no count left to gate on; intraday risk is governed by Orbit's own
            # guardrails and the broker's real-time intraday margin checks.
            "day_trade_rule": {
                "status": "retired",
                "reference": "FINRA Rule 4210 intraday margin standards "
                             "(Regulatory Notice 26-10, effective 2026-06-04)",
                "legacy_day_trades_remaining": tags.get("DayTradesRemaining"),
            },
            "summary_freshness": "unknown",
            "received_at": datetime.now(timezone.utc).isoformat(),
            "persistence_error": self._a._storage_error,
        }

    async def option_parameters(self, underlying_conid: int) -> list[dict]:
        cached = self._a._option_params_cache.get(underlying_conid)
        if cached is not None:
            return cached
        metadata = await self._a.contract_metadata(underlying_conid)

        async def _fetch():
            from services.tws_index_contracts import filter_option_chains
            chains = await self._a._await_data(self._a._ib.reqSecDefOptParamsAsync(
                metadata["symbol"], "", metadata["secType"], underlying_conid
            ))
            return filter_option_chains(chains, metadata)

        result = await self._a._coalescer.run(("opt_params", underlying_conid), _fetch)
        self._a._option_params_cache[underlying_conid] = result
        return result
    async def option_contracts(
        self, underlying_conid: int, expiration: str, strike: float, right: str,
        trading_class: str | None = None,
    ) -> list[dict]:
        from services.tws_index_contracts import select_option_chain
        metadata = await self._a.contract_metadata(underlying_conid)
        chains = await self._a.option_parameters(underlying_conid)
        chain = select_option_chain(chains, metadata, expiration, strike, trading_class=trading_class)
        if chain is None:
            raise IBKRRequestError(422, "Option chain unavailable or ambiguous")
        details = await self._a._await_data(self._a._ib.reqContractDetailsAsync(Contract(
            symbol=metadata["symbol"], secType="OPT", exchange=chain["exchange"] or "SMART", currency="USD",
            lastTradeDateOrContractMonth=expiration, strike=strike, right=right,
            multiplier=chain["multiplier"], tradingClass=chain["trading_class"],
        )))
        out = []
        for d in details:
            if (d.contract.secType == "OPT" and d.contract.currency == "USD"
                and d.contract.right == right and d.contract.strike == strike
                and d.contract.lastTradeDateOrContractMonth[:8] == expiration
                and d.contract.multiplier == "100"):
                meta = self._a._contract_metadata(d)
                self._a._contract_metadata_cache[meta["conid"]] = meta
                out.append(meta)
        return out
    @staticmethod
    def _contract_metadata(detail: object) -> dict:
        contract = detail.contract
        industry = getattr(detail, "industry", "") or ""
        category = getattr(detail, "category", "") or ""
        subcategory = getattr(detail, "subcategory", "") or ""
        sector_etf = TwsMarketReads._metadata_sector(industry, category, subcategory)
        return {
            "source": "tws", "conid": contract.conId,
            "symbol": contract.symbol, "ticker": contract.symbol,
            "companyHeader": getattr(detail, "longName", "") or contract.symbol,
            "secType": contract.secType, "assetClass": contract.secType,
            "currency": contract.currency,
            "listingExchange": contract.primaryExchange or contract.exchange,
            "exchange": contract.exchange,
            "industry": industry or None, "category": category or None,
            "subcategory": subcategory or None, "sector_etf": sector_etf,
            "sector_etf_source": "ibkr" if sector_etf else None,
            "sector_mapping_status": "mapped" if sector_etf else "unknown",
            "multiplier": contract.multiplier or None,
            "trading_class": getattr(contract, "tradingClass", None) or None,
            "strike": contract.strike if contract.secType in ("OPT", "FOP") else None,
            "right": contract.right or None,
            "expiry": contract.lastTradeDateOrContractMonth or None,
            "min_tick": getattr(detail, "minTick", None),
        }
    async def _load_contract_metadata_uncached(self, conid: int) -> dict:
        storage = self._a._storage
        if storage is not None and hasattr(storage, "get_cached_contract_metadata"):
            stored = await storage.get_cached_contract_metadata(conid)
            if stored is not None:
                earliest_ms = stored.pop("_earliest_at", None)
                if earliest_ms is not None:
                    self._a._history_cache.set_earliest(
                        conid, datetime.fromtimestamp(earliest_ms / 1000, tz=timezone.utc)
                    )
                self._a._contract_metadata_cache[conid] = stored
                return dict(stored)

        async def _fetch():
            details = await self._a._await_data(
                self._a._ib.reqContractDetailsAsync(Contract(conId=conid))
            )
            exact = [item for item in details if item.contract.conId == conid]
            if len(exact) != 1:
                raise IBKRRequestError(422, "Contract identity is missing or ambiguous")
            return self._a._contract_metadata(exact[0])

        meta = await self._a._coalescer.run(("contract_meta", conid), _fetch)
        self._a._contract_metadata_cache[conid] = meta
        if storage is not None and hasattr(storage, "upsert_contract_metadata"):
            await storage.upsert_contract_metadata(meta)
        return dict(meta)

    async def contract_metadata(self, conid: int) -> dict:
        self._a._require_data_connection()
        if conid in self._a._contract_metadata_cache:
            metadata = dict(self._a._contract_metadata_cache[conid])
        else:
            metadata = await self._load_contract_metadata_uncached(conid)
        # D57: an owner override wins over IBKR's own category mapping (e.g.
        # IREN belongs to WGMI, not the XLF IBKR derives from its category).
        override = (await self._a._sector_etf_overrides()).get(str(metadata.get("symbol") or "").upper())
        if override:
            metadata["sector_etf"] = override
            metadata["sector_etf_source"] = "override"
            metadata["sector_mapping_status"] = "override"
        return metadata
    async def _sector_etf_overrides(self) -> dict[str, str]:
        """Owner sector-ETF overrides from settings (D57). Read on every call:
        a local SQLite lookup is cheap and changes must take effect at once."""
        if self._a._storage is None:
            return {}
        raw = await self._a._storage.get_setting("orbit.sector_etf_overrides")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except ValueError:
            log.warning("Ignoring invalid orbit.sector_etf_overrides setting")
            return {}
        if not isinstance(data, dict):
            return {}
        overrides = {}
        for key, value in data.items():
            symbol, etf = str(key).strip().upper(), str(value).strip().upper()
            if re.fullmatch(r"[A-Z][A-Z.]{0,9}", symbol) and re.fullmatch(r"[A-Z][A-Z.]{0,9}", etf):
                overrides[symbol] = etf
            else:
                log.warning("Ignoring invalid sector-ETF override %r -> %r", key, value)
        return overrides
    async def resolve_us_stock(self, symbol: str) -> dict | None:
        """Fast 1-call qualification for exact US USD stocks/ETFs, avoiding reqMatchingSymbols pacing."""
        self._a._require_data_connection()
        target = symbol.strip().upper()
        if not target:
            return None
        cached = next((m for m in self._a._contract_metadata_cache.values()
                       if m.get("secType") == "STK" and m.get("currency") == "USD"
                       and str(m.get("symbol", "")).upper() == target), None)
        if cached is not None:
            return dict(cached)
        storage = self._a._storage
        if storage is not None and hasattr(storage, "find_cached_us_stock"):
            stored = await storage.find_cached_us_stock(target)
            if stored is not None:
                earliest_ms = stored.pop("_earliest_at", None)
                if earliest_ms is not None:
                    self._a._history_cache.set_earliest(
                        stored["conid"], datetime.fromtimestamp(earliest_ms / 1000, tz=timezone.utc)
                    )
                self._a._contract_metadata_cache[stored["conid"]] = stored
                return dict(stored)

        async def _fetch():
            details = await self._a._await_data(
                self._a._ib.reqContractDetailsAsync(Stock(target, "SMART", "USD"))
            )
            exact = [
                d for d in (details or [])
                if d.contract.secType == "STK" and d.contract.currency == "USD"
                and d.contract.symbol.upper() == target and d.contract.conId > 0
            ]
            return self._a._contract_metadata(exact[0]) if len(exact) == 1 else None

        try:
            meta = await self._a._coalescer.run(("resolve_stk", target), _fetch)
        except (IBKRError, OSError, RuntimeError, TimeoutError):
            return None
        if meta is None:
            return None
        self._a._contract_metadata_cache[meta["conid"]] = meta
        if storage is not None and hasattr(storage, "upsert_contract_metadata"):
            await storage.upsert_contract_metadata(meta)
        return dict(meta)

    async def search_contract_metadata(self, symbol: str, sec_type: str = "") -> list[dict]:
        self._a._require_data_connection()
        async with self._a._data_semaphore:
            descriptions = await self._a._await_data(self._a._ib.reqMatchingSymbolsAsync(symbol))
        if descriptions is None:
            # ib_async returns None on its own timeout; that is not "no match".
            raise IBKRConnectionError("TWS symbol search timed out")
        candidates = [
            d.contract for d in descriptions or []
            if not sec_type or d.contract.secType == sec_type
        ][:20]
        raw = await asyncio.gather(
            *(self._a.contract_metadata(c.conId) for c in candidates),
            return_exceptions=True,
        )
        results = []
        for item in raw:
            if isinstance(item, IBKRRequestError):
                continue
            if isinstance(item, BaseException):
                raise item
            results.append(item)
        return results
    @staticmethod
    def _history_coverage(bars, earliest):
        # D56: an all-time high is claimed only when this window reaches IBKR's
        # earliest available data. Compared at day granularity because daily and
        # larger bars are stamped at day boundaries in differing timezones.
        window_high = max((b["h"] for b in bars), default=None)
        earliest_at = int(earliest.timestamp() * 1000) if earliest is not None else None
        ath, ath_status, reason = None, "unknown", None
        if not bars or window_high is None:
            reason = "No bars returned for the requested window."
        elif earliest is None:
            reason = "IBKR's earliest-data timestamp is unavailable; coverage is unverified."
        else:
            first_day = datetime.fromtimestamp(bars[0]["t"] / 1000, tz=timezone.utc).date()
            if first_day <= earliest.astimezone(timezone.utc).date():
                ath, ath_status = window_high, "verified"
            else:
                ath_status = "partial"
                reason = (
                    "Window starts after IBKR's earliest available data "
                    f"({earliest.astimezone(timezone.utc).date().isoformat()}); "
                    "earlier highs may exist."
                )
        return earliest_at, window_high, ath, ath_status, reason

    def _build_history_result(self, bars, duration, bar_size, earliest):
        earliest_at, window_high, ath, ath_status, reason = self._history_coverage(bars, earliest)
        return {
            "data": bars, "source": "tws", "outside_rth": False,
            "coverage": {
                "requested_duration": duration, "bar_size": bar_size, "bars": len(bars),
                "first_bar_at": bars[0]["t"] if bars else None,
                "last_bar_at": bars[-1]["t"] if bars else None,
                "earliest_data_at": earliest_at,
                "window_high": window_high,
                "ath": ath, "ath_status": ath_status,
                "reason": reason,
            },
        }

    def _cached_history_hit(self, cache, conid, duration, bar_size, skey, include_earliest):
        if cache is None:
            return None
        cached = cache.get_bars(conid, duration, bar_size, skey)
        if cached is None:
            return None
        if not include_earliest:
            return cached
        has_e, earliest_val = cache.get_earliest(conid)
        if has_e:
            return self._build_history_result(cached["data"], duration, bar_size, earliest_val)
        return None

    async def _resampled_history(self, cache, conid, duration, bar_size, skey, now):
        daily_bars = cache.get_daily_for_resample(conid, duration, skey) if cache else None
        if daily_bars is None:
            daily_res = await self.historical_data(
                conid, duration=duration, bar_size="1 day", include_earliest=False
            )
            daily_bars = daily_res["data"]
        bars = resample_from_daily(daily_bars, bar_size, now)
        result = self._build_history_result(bars, duration, bar_size, None)
        if cache is not None:
            cache.set_bars(conid, duration, bar_size, skey, result)
        return result

    async def historical_data(
        self, conid: int, *, duration: str, bar_size: str, include_earliest: bool = True
    ) -> dict:
        self._a._require_data_connection()
        now = datetime.now(timezone.utc)
        cache = getattr(self._a, "_history_cache", None)
        skey = completed_session_key(now)
        hit = self._cached_history_hit(cache, conid, duration, bar_size, skey, include_earliest)
        if hit is not None:
            return hit
        metadata = await self._a.contract_metadata(conid)
        contract = self._quote_contract(conid, metadata)
        if can_resample_locally(duration, bar_size) and not include_earliest:
            return await self._resampled_history(cache, conid, duration, bar_size, skey, now)

        async def _load_bars():
            if bar_size == "1 day":
                return await fetch_daily_with_sqlite(
                    self._a._storage, conid, duration, now,
                    lambda dur: self._fetch_raw_bars(contract, dur, "1 day"),
                )
            return await self._fetch_raw_bars(contract, duration, bar_size)

        bars_task = self._a._coalescer.singleflight(("hist", conid, duration, bar_size), _load_bars)
        if include_earliest:
            earliest, bars = await asyncio.gather(self._a._earliest_data_at(contract), bars_task)
        else:
            earliest, bars = None, await bars_task
        result = self._build_history_result(bars, duration, bar_size, earliest)
        if cache is not None:
            cache.set_bars(conid, duration, bar_size, skey, result)
        return result

    async def _fetch_raw_bars(self, contract: Contract, duration: str, bar_size: str) -> list[dict]:
        raw = await self._history_request(contract, duration, bar_size)
        return self._bars_from_history(raw)

    async def _earliest_data_at(self, contract: Contract) -> datetime | None:
        """IBKR's earliest available TRADES data for a contract (reqHeadTimeStamp), cached per session & SQLite."""
        cache = getattr(self._a, "_history_cache", None)
        if cache is not None:
            found, cached = cache.get_earliest(contract.conId)
            if found:
                return cached
        storage = self._a._storage
        if storage is not None and hasattr(storage, "get_cached_contract_metadata"):
            stored = await storage.get_cached_contract_metadata(contract.conId)
            if stored and stored.get("_earliest_at") is not None:
                val = datetime.fromtimestamp(stored["_earliest_at"] / 1000, tz=timezone.utc)
                if cache is not None:
                    cache.set_earliest(contract.conId, val)
                return val

        async def _fetch():
            return await self._a._await_data(self._a._ib.reqHeadTimeStampAsync(
                contract, whatToShow="TRADES", useRTH=True, formatDate=2,
            ))

        try:
            head = await self._a._coalescer.run(("head", contract.conId), _fetch)
        except (IBKRError, ConnectionError, asyncio.TimeoutError, OSError, RuntimeError) as exc:
            log.warning("reqHeadTimeStamp failed for conId=%s: %s", contract.conId, exc)
            return None
        if not isinstance(head, datetime):
            return None
        val = head if head.tzinfo is not None else head.replace(tzinfo=timezone.utc)
        if cache is not None:
            cache.set_earliest(contract.conId, val)
        if storage is not None and hasattr(storage, "upsert_daily_bars"):
            await storage.upsert_daily_bars(contract.conId, [], earliest_at=int(val.timestamp() * 1000))
        return val

    async def refresh_open_orders(self) -> None:
        self._a._require_data_connection()
        await self._a._await_data(self._a._ib.reqOpenOrdersAsync())
