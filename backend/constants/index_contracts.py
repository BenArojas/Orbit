"""Registry of supported US index underlyings for Orbit options and charts."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IndexContractSpec:
    symbol: str
    exchange: str
    currency: str
    option_exchanges: tuple[str, ...]
    preferred_trading_classes: tuple[str, ...]
    multiplier: str = "100"
    smaller_alternative: str | None = None
    smaller_budget_threshold: float | None = None


US_INDEX_SPECS: dict[str, IndexContractSpec] = {
    "SPX": IndexContractSpec(
        symbol="SPX",
        exchange="CBOE",
        currency="USD",
        option_exchanges=("SMART", "CBOE"),
        preferred_trading_classes=("SPXW", "SPX"),
        smaller_alternative="XSP",
        smaller_budget_threshold=500.0,
    ),
    "XSP": IndexContractSpec(
        symbol="XSP",
        exchange="CBOE",
        currency="USD",
        option_exchanges=("SMART", "CBOE"),
        preferred_trading_classes=("XSP",),
    ),
    "NDX": IndexContractSpec(
        symbol="NDX",
        exchange="NASDAQ",
        currency="USD",
        option_exchanges=("SMART", "CBOE", "NASDAQ"),
        preferred_trading_classes=("NDXP", "NDX"),
    ),
    "RUT": IndexContractSpec(
        symbol="RUT",
        exchange="RUSSELL",
        currency="USD",
        option_exchanges=("SMART", "CBOE"),
        preferred_trading_classes=("RUTW", "RUT"),
    ),
}


def get_index_spec(symbol: str) -> IndexContractSpec | None:
    """Return the known US index spec for a symbol, or None if not an index."""
    return US_INDEX_SPECS.get(symbol.strip().upper())


def is_supported_index(symbol: str) -> bool:
    """Return True if symbol is a supported US index underlying."""
    return get_index_spec(symbol) is not None
