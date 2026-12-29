"""Pydantic v2 contracts for safe read-only NL-to-SQL Review analytics cards."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AnalyticsViewKind = Literal["table", "bar", "line"]
AnalyticsColumnFormat = Literal["text", "number", "r_multiple", "percent", "usd", "date"]
AnalyticsCellValue = str | int | float | bool | None
AnalyticsCardStatus = Literal["available", "partial", "unavailable"]


class AnalyticsQueryInput(BaseModel):
    """Structured tool arguments for `analyze_review_sql`."""

    question: str = Field(min_length=1, max_length=500)
    preferred_view: AnalyticsViewKind | None = None


class AnalyticsColumn(BaseModel):
    """Typed column metadata for an analytics result table/chart."""

    key: str
    label: str
    format: AnalyticsColumnFormat = "text"


class AnalyticsChartSpec(BaseModel):
    """Chart axis specification derived from tabular SQL output."""

    kind: Literal["bar", "line"]
    x_key: str
    y_key: str
    y_label: str
    y_format: AnalyticsColumnFormat = "number"


class ReviewAnalyticsCard(BaseModel):
    """Inline AgentDock card rendering a verified read-only Review analytics query."""

    kind: Literal["review_analytics"] = "review_analytics"
    id: str
    title: str
    question: str
    status: AnalyticsCardStatus
    view: AnalyticsViewKind = "table"
    sql: str | None = None
    columns: list[AnalyticsColumn] = Field(default_factory=list)
    rows: list[dict[str, AnalyticsCellValue]] = Field(default_factory=list)
    chart: AnalyticsChartSpec | None = None
    row_count: int = 0
    truncated: bool = False
    note: str | None = None
