"""Unit tests for persistent push-based TwsAccountCache."""
import asyncio
from types import SimpleNamespace as NS

from services.tws_account_cache import TwsAccountCache


class _Evt:
    def __init__(self) -> None:
        self._h: list = []

    def __iadd__(self, fn):
        self._h.append(fn)
        return self

    def __isub__(self, fn):
        self._h = [h for h in self._h if h is not fn]
        return self

    def emit(self, *args):
        for h in list(self._h):
            h(*args)


class _FakeAccountIB:
    def __init__(self) -> None:
        self.accountSummaryEvent = _Evt()
        self.requests = 0
        self._next_id = 1
        self._futs: dict[int, asyncio.Future] = {}
        self.client = NS(
            getReqId=self._get_id,
            reqAccountSummary=self._req_summary,
            cancelAccountSummary=lambda _rid: None,
        )
        self.wrapper = NS(
            startReq=self._start_req,
            _endReq=lambda rid: self._futs.pop(rid, None),
        )

    def _get_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def _start_req(self, rid: int) -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        self._futs[rid] = fut
        return fut

    def _req_summary(self, rid: int, _group: str, _tags: str) -> None:
        self.requests += 1
        async def _emit():
            await asyncio.sleep(0.01)
            self.accountSummaryEvent.emit(NS(account="DU123", tag="BuyingPower", value="90000", currency="USD"))
            fut = self._futs.pop(rid, None)
            if fut and not fut.done():
                fut.set_result([])
        asyncio.get_running_loop().create_task(_emit())

    def isConnected(self) -> bool:
        return True


async def test_account_cache_serves_warm_and_refreshes_when_marked_stale():
    ib = _FakeAccountIB()
    adapter = NS(
        _ib=ib,
        assert_trading_identity=lambda: "DU123",
        _await_data=lambda fut: fut,
    )
    cache = TwsAccountCache(adapter)
    await cache.start("DU123")
    await asyncio.sleep(0.03)
    assert ib.requests == 1

    snap1 = await cache.get_snapshot()
    snap2 = await cache.get_snapshot()
    assert snap1["summary"]["BuyingPower"]["value"] == "90000"
    assert snap2["summary_freshness"] == "fresh"
    assert ib.requests == 1  # Zero extra IBKR round-trips!

    cache.mark_stale()
    snap3 = await cache.get_snapshot()
    assert snap3["summary_freshness"] == "fresh"
    assert ib.requests == 2  # Forced refresh after stale mark!
    cache.stop()


async def test_net_liquidation_tick_does_not_clear_stale_buying_power():
    ib = _FakeAccountIB()
    adapter = NS(_ib=ib, assert_trading_identity=lambda: "DU123", _await_data=lambda fut: fut)
    cache = TwsAccountCache(adapter)
    await cache.start("DU123")
    await asyncio.sleep(0.03)
    assert ib.requests == 1

    cache.mark_stale()
    # Emit a NetLiquidation push update without BuyingPower
    ib.accountSummaryEvent.emit(NS(account="DU123", tag="NetLiquidation", value="99000", currency="USD"))
    # Must NOT treat BuyingPower as fresh -> triggers a forced refresh!
    snap = await cache.get_snapshot()
    assert ib.requests == 2 and snap["summary_freshness"] == "fresh"
    cache.stop()
