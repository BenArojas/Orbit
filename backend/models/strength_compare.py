from typing import TypedDict

from models.chart_timeframe import ChartTimeframe


class StrengthCandle(TypedDict):
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class StrengthSeries(TypedDict):
    conid: int | None
    symbol: str | None
    candles: list[StrengthCandle]
    issue: str | None


class StrengthSession(TypedDict):
    date: str
    open: int
    close: int
    is_open: bool


class ComparisonSnapshot(TypedDict):
    timeframe: ChartTimeframe
    stock: StrengthSeries
    market: StrengthSeries
    sector: StrengthSeries
    session: StrengthSession | None
