"""Opt-in, request-local timing. All timestamps use the sidecar monotonic clock."""
import json
import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import monotonic_ns


@dataclass
class SubmitTrace:
    received_ns: int
    first_place_ns: int | None = None
    reads: dict[str, tuple[int, int]] = field(default_factory=dict)

    def header(self) -> bytes:
        end = self.first_place_ns
        intervals = sorted((start, stop) for start, stop in self.reads.values() if end and stop <= end)
        covered, cursor = 0, self.received_ns
        for start, stop in intervals:
            covered += max(0, stop - max(start, cursor))
            cursor = max(cursor, stop)
        total = end - self.received_ns if end is not None else None
        return json.dumps({
            "received_ms": self.received_ns / 1e6,
            "to_place_ms": total / 1e6 if total is not None else None,
            "read_ms": {key: (stop - start) / 1e6 for key, (start, stop) in self.reads.items()},
            "read_union_ms": covered / 1e6 if total is not None else None,
            "local_ms": (total - covered) / 1e6 if total is not None else None,
        }, separators=(",", ":")).encode()


_trace: ContextVar[SubmitTrace | None] = ContextVar("submit_trace", default=None)


def latency_enabled() -> bool:
    return os.environ.get("ORBIT_LATENCY_BENCHMARK") == "1"


def begin_submit_trace(received_ns: int):
    return _trace.set(SubmitTrace(received_ns))


def end_submit_trace(token) -> None:
    _trace.reset(token)


def submit_trace() -> SubmitTrace | None:
    return _trace.get()


def mark_place_order() -> None:
    trace = submit_trace()
    if trace is not None and trace.first_place_ns is None:
        trace.first_place_ns = monotonic_ns()


@contextmanager
def time_read(name: str):
    trace = submit_trace()
    if trace is None:
        yield
        return
    start = monotonic_ns()
    try:
        yield
    finally:
        trace.reads[name] = (start, monotonic_ns())
