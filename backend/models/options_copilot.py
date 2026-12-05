"""Pydantic contracts for Options Copilot, Mini Option Chain, and WhatIf previews."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.plan_engine import Money

LiquidityStatus = Literal["liquid", "wide_spread", "thin", "unavailable"]


class OptionIntentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=1, max_length=12)
    direction: Literal["up", "down", "breakout", "bounce"]
    timeframe: Literal["today", "days", "weeks"]
    risk_budget: Money
    trigger_level: Money | None = None
    target_level: Money | None = None
    stop_level: Money | None = None


class ProGreeksDetails(BaseModel):
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    iv: float | None = None
    dte: int


class PlainEnglishRiskCard(BaseModel):
    headline: str
    max_loss: str
    estimated_profit_at_target: str | None = None
    breakeven: str
    contracts: int
    net_cost_per_contract: str
    liquidity_status: LiquidityStatus = "unavailable"
    liquidity_warning: str | None = None


class OptionChoiceCard(BaseModel):
    tier: Literal["steady", "balanced", "high_leverage"]
    label: str
    strategy_summary: str
    instrument: Literal["option", "option_spread"]
    risk_card: PlainEnglishRiskCard
    pro_details: ProGreeksDetails
    suggested_draft: dict


class OptionIntentResponse(BaseModel):
    underlying_conid: int
    underlying_symbol: str
    underlying_sec_type: Literal["STK", "IND"]
    spot_price: float | None = None
    expiration: str | None = None
    dte: int | None = None
    chart_levels: dict[str, float | None] = Field(default_factory=dict)
    expected_move: float | None = None
    smaller_underlying_hint: str | None = None
    choices: list[OptionChoiceCard] = Field(default_factory=list)


class MiniChainLeg(BaseModel):
    conid: int
    right: Literal["C", "P"]
    bid: float | None = None
    ask: float | None = None
    mid: float | None = None
    last: float | None = None
    spread: float | None = None
    spread_pct: float | None = None
    volume: float | None = None
    liquidity_status: LiquidityStatus = "unavailable"
    liquidity_warning: str | None = None
    pro_details: ProGreeksDetails


class MiniChainStrike(BaseModel):
    strike: float
    is_atm: bool = False
    call: MiniChainLeg | None = None
    put: MiniChainLeg | None = None


class MiniOptionChainResponse(BaseModel):
    underlying_conid: int
    underlying_symbol: str
    spot_price: float | None = None
    expiration: str
    dte: int
    expected_move: float | None = None
    strikes: list[MiniChainStrike] = Field(default_factory=list)


class WhatIfPreview(BaseModel):
    status: Literal["available", "unavailable"] = "unavailable"
    init_margin_change: str | None = None
    maint_margin_change: str | None = None
    equity_with_loan_change: str | None = None
    commission: str | None = None
    min_commission: str | None = None
    max_commission: str | None = None
    commission_currency: str | None = None
    warning_text: str | None = None
