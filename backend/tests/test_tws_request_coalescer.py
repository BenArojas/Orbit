"""Unit tests for singleflight coalescing and adaptive IBKR concurrency."""
import asyncio

from services.tws_request_coalescer import TwsRequestCoalescer


async def test_singleflight_deduplicates_concurrent_identical_calls():
    coalescer = TwsRequestCoalescer(initial_concurrency=8)
    calls = 0

    async def _work():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return "ok"

    results = await asyncio.gather(*(coalescer.run(("k", 1), _work) for _ in range(10)))
    assert results == ["ok"] * 10
    assert calls == 1


async def test_nested_singleflight_to_run_never_deadlocks():
    coalescer = TwsRequestCoalescer(initial_concurrency=2, min_concurrency=1, max_concurrency=4)

    async def _outer(i: int) -> int:
        return await coalescer.singleflight(
            ("outer", i),
            lambda: coalescer.run(("inner", i), lambda: asyncio.sleep(0.01, result=i * 2)),
        )

    out = await asyncio.wait_for(asyncio.gather(*(_outer(i) for i in range(8))), timeout=2.0)
    assert out == [i * 2 for i in range(8)]


def test_adaptive_limit_halves_on_pacing_and_recovers():
    coalescer = TwsRequestCoalescer(initial_concurrency=10, min_concurrency=2, max_concurrency=12)
    coalescer.record_pacing_warning()
    assert coalescer.current_limit() == 5
    coalescer.record_pacing_warning()
    assert coalescer.current_limit() == 2
    for _ in range(8):
        coalescer.record_success()
    assert coalescer.current_limit() == 3
