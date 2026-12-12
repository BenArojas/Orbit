"""Pydantic contracts for Scenario Trees (Primary Plan + Ready Sub-Plans)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.plan_engine import Money

BranchKind = Literal["primary", "on_target", "on_invalidation", "on_reclaim", "conditional"]
TriggerCondition = Literal["above", "below", "at_level"]
SurfaceState = Literal[
    "watching",
    "near_trigger",
    "ready_for_confirmation",
    "stop_alert",
    "submitted",
    "inactive",
]


class ScenarioBranchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str = Field(min_length=1, max_length=100)
    parent_node_id: str | None = None
    label: str = Field(min_length=1, max_length=120)
    branch_kind: BranchKind = "conditional"
    trigger_price: Money | None = None
    trigger_condition: TriggerCondition | None = None


class ScenarioTreeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    underlying_conid: int = Field(gt=0)
    underlying_symbol: str = Field(min_length=1, max_length=12)
    primary_plan_id: str = Field(min_length=1, max_length=100)
    primary_label: str = Field(default="Primary plan", min_length=1, max_length=120)
    branches: list[ScenarioBranchCreate] = Field(default_factory=list, max_length=6)


class ScenarioNodeRecord(BaseModel):
    id: str
    tree_id: str
    parent_node_id: str | None = None
    plan_id: str
    label: str
    branch_kind: BranchKind
    trigger_price: str | None = None
    trigger_condition: TriggerCondition | None = None
    status: str = "ready"
    created_at: str


class ScenarioTreeRecord(BaseModel):
    id: str
    root_plan_id: str
    name: str
    underlying_conid: int
    underlying_symbol: str
    created_at: str
    updated_at: str
    nodes: list[ScenarioNodeRecord] = Field(default_factory=list)


class ScenarioNodeLiveState(BaseModel):
    node_id: str
    plan_revision: int
    parent_node_id: str | None = None
    plan_id: str
    label: str
    branch_kind: BranchKind
    surface_state: SurfaceState
    surface_reason: str | None = None
    option_live: dict | None = None


class ScenarioTreeLiveStatus(BaseModel):
    tree_id: str
    name: str
    underlying_conid: int
    underlying_symbol: str
    underlying_price: float | None = None
    checked_at: str
    market_data_type: str
    valid_until: datetime | None
    order_submission: Literal[False] = False
    nodes: list[ScenarioNodeLiveState] = Field(default_factory=list)
