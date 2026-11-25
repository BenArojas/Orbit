"""Option picker response contracts from TWS."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


OptionRight = Literal["C", "P"]
OptionType = Literal["call", "put"]


class OptionContract(BaseModel):
    """One TWS contract returned by the picker."""
    contract_id: int = Field(alias="contractId")
    underlying_conid: int = Field(alias="underlyingConid")
    expiration: str
    strike: float
    right: OptionRight
    type: OptionType
    symbol: str = ""
    last_price: Optional[float] = Field(default=None, alias="lastPrice")
    bid: Optional[float] = None
    ask: Optional[float] = None
    volume: Optional[float] = None
    delta: Optional[float] = None
    bid_size: Optional[float] = Field(default=None, alias="bidSize")
    ask_size: Optional[float] = Field(default=None, alias="askSize")
    greeks: dict[str, float | None] | None = None
    greeks_status: Literal["available", "unavailable"] = "unavailable"
    market_data_type: str = "unknown"
    freshness: str = "unknown"

    model_config = ConfigDict(populate_by_name=True)


class OptionExpirationsResponse(BaseModel):
    """Available option expirations for one underlying conid."""
    underlying_conid: int
    symbol: str
    expirations: list[str]


class OptionChainResponse(BaseModel):
    """Strike skeleton for one underlying and expiration."""
    underlying_conid: int
    expiration: str
    all_strikes: list[float]
    chain: dict[str, dict[str, OptionContract]] = Field(default_factory=dict)


class SingleOptionStrikeResponse(BaseModel):
    """Lazy-loaded call/put contracts for one strike."""
    strike: float
    data: dict[str, OptionContract]
