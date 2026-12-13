"""Single-flight concurrency and rolling history budget for scanner discovery and sector loads."""
from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, TypeVar

T = TypeVar("T")


class DiscoveryBudgetExhausted(Exception):
    """Raised when the rolling history allowance or queue cap is reached."""

    def __init__(self, code: str, retry_after_ms: int) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after_ms = max(100, int(retry_after_ms))


class DiscoveryGenerationInvalidated(Exception):
    """Raised when the connection generation changed while work was queued or in flight."""


@dataclass
class _Flight:
    generation: int
    task: asyncio.Task[Any]
    subscribers: int = 0


class DiscoveryBudget:
    """Coordinates single-flight coalescing, bounded concurrency, and rolling 60s history starts."""

    def __init__(
        self,
        *,
        max_concurrency: int = 2,
        max_history_per_window: int = 30,
        history_window_sec: float = 60.0,
        max_queue: int = 64,
        mono: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_concurrency = max(1, max_concurrency)
        self._max_history = max(1, max_history_per_window)
        self._window_sec = max(1.0, history_window_sec)
        self._max_queue = max(1, max_queue)
        self._mono = mono
        self._sem = asyncio.Semaphore(self._max_concurrency)
        self._generation = 0
        self._connection_id: str | None = None
        self._in_flight: dict[str, _Flight] = {}
        self._history_starts: deque[float] = deque()
        self._waiting = 0
        self._active = 0
        self.metrics: dict[str, int] = {
            "calls_started": 0,
            "coalesced": 0,
            "cancellations": 0,
            "history_starts": 0,
            "budget_rejections": 0,
            "max_active": 0,
        }

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def queue_depth(self) -> int:
        return self._waiting

    @property
    def active_count(self) -> int:
        return self._active

    def invalidate(self, connection_id: str | None = None) -> None:
        self._generation += 1
        self._connection_id = connection_id
        for flight in list(self._in_flight.values()):
            if not flight.task.done():
                flight.task.cancel()
        self._in_flight.clear()
        self._history_starts.clear()

    def _prune_history(self, now: float) -> None:
        cutoff = now - self._window_sec
        while self._history_starts and self._history_starts[0] <= cutoff:
            self._history_starts.popleft()

    def _reserve_history_slot(self) -> None:
        now = self._mono()
        self._prune_history(now)
        if len(self._history_starts) >= self._max_history:
            oldest = self._history_starts[0]
            retry_ms = int(max(0.1, self._window_sec - (now - oldest)) * 1000)
            self.metrics["budget_rejections"] += 1
            raise DiscoveryBudgetExhausted("history_budget_exceeded", retry_ms)
        self._history_starts.append(now)
        self.metrics["history_starts"] += 1

    async def _execute(
        self,
        key: str,
        generation: int,
        operation: Callable[[], Awaitable[T]],
        *,
        is_history: bool,
    ) -> T:
        if self._waiting >= self._max_queue:
            self.metrics["budget_rejections"] += 1
            raise DiscoveryBudgetExhausted("queue_full", 2000)
        self._waiting += 1
        decremented = False
        try:
            async with self._sem:
                self._waiting -= 1
                decremented = True
                if generation != self._generation:
                    raise DiscoveryGenerationInvalidated()
                if is_history:
                    self._reserve_history_slot()
                self._active += 1
                self.metrics["calls_started"] += 1
                if self._active > self.metrics["max_active"]:
                    self.metrics["max_active"] = self._active
                try:
                    result = await operation()
                finally:
                    self._active -= 1
                if generation != self._generation:
                    raise DiscoveryGenerationInvalidated()
                return result
        finally:
            if not decremented:
                self._waiting = max(0, self._waiting - 1)

    async def run(
        self,
        key: str,
        operation: Callable[[], Awaitable[T]],
        *,
        is_history: bool = False,
    ) -> T:
        generation = self._generation
        flight = self._in_flight.get(key)
        if flight is not None and flight.generation == generation and not flight.task.done():
            self.metrics["coalesced"] += 1
        else:
            task = asyncio.create_task(self._execute(key, generation, operation, is_history=is_history))
            flight = _Flight(generation=generation, task=task, subscribers=0)
            self._in_flight[key] = flight
        flight.subscribers += 1
        try:
            return await asyncio.shield(flight.task)
        except asyncio.CancelledError:
            self.metrics["cancellations"] += 1
            if generation != self._generation:
                raise DiscoveryGenerationInvalidated() from None
            raise
        finally:
            flight.subscribers -= 1
            if flight.subscribers <= 0:
                if not flight.task.done():
                    flight.task.cancel()
                if self._in_flight.get(key) is flight:
                    self._in_flight.pop(key, None)
