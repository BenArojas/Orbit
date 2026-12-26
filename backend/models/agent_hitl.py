"""Pydantic v2 contracts for LangGraph pause-and-confirm HITL alert and draft cards."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.agent_thesis_builder import ThesisResumeEdits

HitlCardState = Literal["pending_confirm", "confirmed", "cancelled", "unavailable"]
AlertDirection = Literal["crosses_above", "crosses_below"]
DraftHorizon = Literal["intraday", "swing"]


class HitlAlertCard(BaseModel):
    kind: Literal["hitl_alert"] = "hitl_alert"
    id: str
    thread_id: str
    interrupt_id: str | None = None
    state: HitlCardState
    symbol: str
    conid: int | None = None
    name: str
    price: float | None = None
    direction: AlertDirection = "crosses_above"
    saved_rule_id: int | None = None
    error_message: str | None = None


class HitlDraftCard(BaseModel):
    kind: Literal["hitl_draft"] = "hitl_draft"
    id: str
    thread_id: str
    interrupt_id: str | None = None
    state: HitlCardState
    symbol: str
    conid: int | None = None
    horizon: DraftHorizon = "swing"
    playbook: str | None = None
    risk_budget: str | None = None
    trigger: str | None = None
    entry: str | None = None
    stop: str | None = None
    targets: list[str] = Field(default_factory=list)
    quantity: int | None = None
    planned_risk: str | None = None
    max_risk: str | None = None
    saved_plan_id: str | None = None
    error_message: str | None = None


class HitlAlertEdits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    direction: AlertDirection | None = None


class HitlDraftEdits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    horizon: DraftHorizon | None = None
    risk_budget: str | None = None
    trigger: str | None = None
    entry: str | None = None
    stop: str | None = None
    targets: list[str] | None = None


class HitlResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: str = Field(min_length=1, max_length=128)
    interrupt_id: str = Field(min_length=1, max_length=128)
    decision: Literal["confirm", "cancel"]
    graph_kind: Literal["hitl", "thesis"] = "hitl"
    alert_edits: HitlAlertEdits | None = None
    draft_edits: HitlDraftEdits | None = None
    thesis_edits: ThesisResumeEdits | None = None
