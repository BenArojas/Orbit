"""Singleflight deduplication and adaptive IBKR historical concurrency gate."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


class TwsRequestCoalescer:
    """Coalesce identical in-flight IBKR requests and adapt concurrency to pacing warnings."""

    def __init__(
        self,
        *,
        initial_concurrency: int = 10,
        min_concurrency: int = 2,
        max_concurrency: int = 16,
    ) -> None:
        self._limit = max(min_concurrency, min(initial_concurrency, max_concurrency))
        self._min = min_concurrency
        self._max = max_concurrency
        self._active = 0
        self._success_streak = 0
        self._cond: asyncio.Condition | None = None
        self._cond_loop: asyncio.AbstractEventLoop | None = None
        self._inflight: dict[tuple, asyncio.Future] = {}

    def _condition(self) -> asyncio.Condition:
        loop = asyncio.get_running_loop()
        if self._cond is None or self._cond_loop is not loop:
            self._cond = asyncio.Condition()
            self._cond_loop = loop
        return self._cond

    def current_limit(self) -> int:
        return self._limit

    def record_pacing_warning(self) -> None:
        self._success_streak = 0
        self._limit = max(self._min, self._limit // 2)

    def record_success(self) -> None:
        self._success_streak += 1
        if self._success_streak >= 8 and self._limit < self._max:
            self._limit += 1
            self._success_streak = 0

    async def _acquire(self) -> None:
        cond = self._condition()
        async with cond:
            while self._active >= self._limit:
                await cond.wait()
            self._active += 1

    async def _release(self) -> None:
        cond = self._condition()
        async with cond:
            self._active = max(0, self._active - 1)
            cond.notify()

    async def singleflight(self, key: tuple, fn: Callable[[], Awaitable[T]]) -> T:
        """Deduplicate concurrent callers without holding a concurrency slot."""
        existing = self._inflight.get(key)
        if existing is not None and not existing.done():
            return await asyncio.shield(existing)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._inflight[key] = fut
        try:
            result = await fn()
            if not fut.done():
                fut.set_result(result)
            return result
        except BaseException as exc:
            if not fut.done():
                fut.set_exception(exc)
            raise
        finally:
            if self._inflight.get(key) is fut:
                self._inflight.pop(key, None)

    async def run(self, key: tuple, fn: Callable[[], Awaitable[T]]) -> T:
        """Deduplicate AND gate a leaf IBKR wire call under the adaptive concurrency limit."""
        async def _gated() -> T:
            await self._acquire()
            try:
                result = await fn()
            finally:
                await self._release()
            self.record_success()
            return result

        return await self.singleflight(key, _gated)

    def reset(self) -> None:
        self._inflight.clear()
        self._active = 0
