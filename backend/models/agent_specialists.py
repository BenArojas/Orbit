"""Pydantic v2 contracts for LangGraph parallel specialist investigation cards."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from models.agent_rag import RagCitationItem

SpecialistId = Literal["playbooks", "catalysts", "portfolio_risk", "memory"]
SpecialistSeverity = Literal["clear", "info", "warn", "risk", "private", "unavailable"]
SpecialistVerdict = Literal["clear", "caution", "high_risk", "partial"]
SpecialistFocus = Literal["full", "catalysts", "risk"]
PlaybookId = Literal["lpb", "bo", "bor", "ath", "orb"]


class SpecialistQueryInput(BaseModel):
    """Validated input for `run_specialist_investigation`."""

    symbol: str
    playbook_id: PlaybookId | None = None
    focus: SpecialistFocus = "full"


class SpecialistSection(BaseModel):
    """Normalized outcome of one parallel specialist check."""

    specialist: SpecialistId
    label: str
    severity: SpecialistSeverity
    headline: str
    details: list[str] = Field(default_factory=list)
    privacy_gated: bool = False


class SpecialistInvestigationCard(BaseModel):
    """Unified inline card rendered in AgentDock after parallel specialist checks converge."""

    kind: Literal["specialist_investigation"] = "specialist_investigation"
    id: str
    symbol: str
    playbook_id: PlaybookId | None = None
    status: Literal["available", "partial", "unavailable"]
    verdict: SpecialistVerdict
    summary: str
    sections: list[SpecialistSection] = Field(default_factory=list)
    citations: list[RagCitationItem] = Field(default_factory=list)
    shared_positions: bool = False
    used_memory: bool = False
    as_of: str | None = None
