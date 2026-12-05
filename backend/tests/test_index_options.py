"""Tests for US index underlying support (SPX, XSP, NDX, RUT) and option chain disambiguation."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from constants.index_contracts import get_index_spec, is_supported_index
from models.plan_engine import PlanDraft
from services.plan_preflight import verify_engine_contract
from services.tws_index_contracts import (
    build_quote_contract,
    filter_option_chains,
    resolve_us_index,
    select_option_chain,
)


def test_supported_indices_registry():
    for sym in ("SPX", "XSP", "NDX", "RUT"):
        assert is_supported_index(sym)
        assert get_index_spec(sym) is not None
    assert not is_supported_index("AAPL")
    assert get_index_spec("SPX").smaller_alternative == "XSP"


def test_build_quote_contract_handles_ind_and_stk():
    spx = build_quote_contract(416904, {"secType": "IND", "symbol": "SPX", "currency": "USD"})
    assert spx.secType == "IND"
    assert spx.exchange == "CBOE"
    aapl = build_quote_contract(265598, {"secType": "STK", "symbol": "AAPL", "listingExchange": "NASDAQ"})
    assert aapl.exchange == "SMART"
    assert aapl.primaryExchange == "NASDAQ"


def test_filter_and_select_index_option_chains_prefers_spxw():
    raw_chains = [
        SimpleNamespace(exchange="CBOE", tradingClass="SPX", multiplier="100", expirations={"20261218"}, strikes={5950.0, 5980.0}),
        SimpleNamespace(exchange="CBOE", tradingClass="SPXW", multiplier="100", expirations={"20261218"}, strikes={5950.0, 5980.0}),
        SimpleNamespace(exchange="BOX", tradingClass="SPX", multiplier="100", expirations={"20261218"}, strikes={5950.0}),
    ]
    meta = {"secType": "IND", "symbol": "SPX"}
    filtered = filter_option_chains(raw_chains, meta)
    assert len(filtered) == 2
    picked = select_option_chain(filtered, meta, "20261218", 5950.0)
    assert picked is not None
    assert picked["trading_class"] == "SPXW"
    explicit = select_option_chain(filtered, meta, "20261218", 5950.0, trading_class="SPX")
    assert explicit is not None
    assert explicit["trading_class"] == "SPX"


async def test_resolve_us_index_qualifies_and_caches():
    detail = SimpleNamespace(
        contract=SimpleNamespace(
            conId=416904, symbol="SPX", secType="IND", currency="USD",
            exchange="CBOE", primaryExchange="", multiplier="", strike=0.0, right="",
            lastTradeDateOrContractMonth="",
        ),
        longName="S&P 500 Stock Index",
        minTick=0.05,
    )
    async def _await_data(coro):
        return await coro

    async def _run(_k, fn):
        return await fn()

    adapter = SimpleNamespace(
        _require_data_connection=lambda: None,
        _contract_metadata_cache={},
        _storage=None,
        _history_cache=SimpleNamespace(set_earliest=lambda *_a: None),
        _ib=SimpleNamespace(reqContractDetailsAsync=AsyncMock(return_value=[detail])),
        _await_data=_await_data,
        _coalescer=SimpleNamespace(run=_run),
        _contract_metadata=lambda d: {
            "conid": d.contract.conId, "symbol": d.contract.symbol, "secType": "IND",
            "currency": "USD", "exchange": "CBOE", "companyHeader": d.longName,
        },
    )
    meta = await resolve_us_index(adapter, "spx")
    assert meta is not None
    assert meta["conid"] == 416904
    assert meta["secType"] == "IND"
    # Second call hits cache without calling IBKR again
    meta2 = await resolve_us_index(adapter, "SPX")
    assert meta2["conid"] == 416904
    assert adapter._ib.reqContractDetailsAsync.call_count == 1


def test_verify_engine_contract_accepts_index_options():
    draft = PlanDraft(conid=7001, instrument="option", entry="12.50", risk_budget="1500")
    spx_put_meta = {"secType": "OPT", "currency": "USD", "multiplier": "100", "right": "P", "symbol": "SPX"}
    verify_engine_contract(spx_put_meta, draft)
    with pytest.raises(ValueError):
        verify_engine_contract({**spx_put_meta, "secType": "IND"}, draft)
