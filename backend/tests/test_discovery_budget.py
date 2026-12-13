"""Tests for DiscoveryBudget single-flight coalescing, concurrency caps, and rolling history allowance."""
from __future__ import annotations

import asyncio

import pytest

from services.discovery_budget import (
    DiscoveryBudget,
    DiscoveryBudgetExhausted,
    DiscoveryGenerationInvalidated,
)


@pytest.mark.asyncio
async def test_budget_coalesces_concurrent_identical_keys():
    budget = DiscoveryBudget(max_concurrency=2, max_history_per_window=30)
    gate = asyncio.Event()
    calls = 0

    async def op():
        nonlocal calls
        calls += 1
        await gate.wait()
        return "ok"

    tasks = [asyncio.create_task(budget.run("k1", op, is_history=True)) for _ in range(5)]
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    gate.set()
    results = await asyncio.gather(*tasks)

    assert results == ["ok"] * 5
    assert calls == 1
    assert budget.metrics["coalesced"] == 4
    assert budget.metrics["history_starts"] == 1


@pytest.mark.asyncio
async def test_budget_enforces_max_concurrency_and_rolling_60s_history_cap():
    now = {"t": 100.0}
    budget = DiscoveryBudget(
        max_concurrency=2,
        max_history_per_window=30,
        history_window_sec=60.0,
        mono=lambda: now["t"],
    )

    async def fast_op(i: int):
        await asyncio.sleep(0)
        return i

    # Run 30 distinct history calls concurrently -> max_active never exceeds 2
    res = await asyncio.gather(*(budget.run(f"h:{i}", lambda i=i: fast_op(i), is_history=True) for i in range(30)))
    assert len(res) == 30
    assert budget.metrics["max_active"] <= 2
    assert budget.metrics["history_starts"] == 30

    # 31st within the same 60s window is rejected with retry_after_ms
    with pytest.raises(DiscoveryBudgetExhausted) as exc:
        await budget.run("h:31", lambda: fast_op(31), is_history=True)
    assert exc.value.code == "history_budget_exceeded"
    assert exc.value.retry_after_ms > 0

    # Advancing clock past 60s re-opens the window
    now["t"] += 61.0
    assert await budget.run("h:31", lambda: fast_op(31), is_history=True) == 31


@pytest.mark.asyncio
async def test_budget_invalidate_cancels_in_flight_work_cleanly():
    budget = DiscoveryBudget(max_concurrency=2)
    started = asyncio.Event()

    async def slow_op():
        started.set()
        await asyncio.sleep(10)
        return "late"

    task = asyncio.create_task(budget.run("slow", slow_op, is_history=True))
    await started.wait()
    budget.invalidate("conn-2")
    with pytest.raises(DiscoveryGenerationInvalidated):
        await task
    assert budget.active_count == 0
    assert budget.queue_depth == 0
