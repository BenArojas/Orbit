"""Layer-1 sqlglot AST allowlist validator and result-to-chart shape inference."""
from __future__ import annotations

import re
from typing import Any, Literal

import sqlglot
from sqlglot import exp

from models.agent_analytics import (
    AnalyticsCellValue,
    AnalyticsChartSpec,
    AnalyticsColumn,
    AnalyticsColumnFormat,
    AnalyticsViewKind,
)

ALLOWED_TABLES = frozenset({"review_trades", "review_debriefs", "review_playbooks"})
MAX_SQL_ROWS = 200
MAX_CARD_ROWS = 50
_FORBIDDEN_FUNCTIONS = frozenset({
    "load_extension",
    "sqlite_version",
    "sqlite_source_id",
    "sqlite_compileoption_used",
    "sqlite_compileoption_get",
    "randomblob",
    "zeroblob",
    "printf",
    "format",
    "fts5",
})
_FORBIDDEN_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Command,
    exp.Pragma,
    exp.Commit,
    exp.Rollback,
    exp.Transaction,
)
_DATE_RE = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")


class SqlGuardError(ValueError):
    """Raised when a generated SQL statement violates the read-only AST policy."""


def _collect_cte_names(tree: exp.Expression) -> set[str]:
    names: set[str] = set()
    for cte in tree.find_all(exp.CTE):
        alias = (cte.alias_or_name or "").strip().lower()
        if not alias:
            continue
        if alias.startswith("sqlite_"):
            raise SqlGuardError(f"CTE name '{alias}' is not allowed.")
        names.add(alias)
    return names


def _check_tables(tree: exp.Expression, cte_names: set[str]) -> None:
    for table in tree.find_all(exp.Table):
        if table.db or table.catalog:
            raise SqlGuardError("Cross-database or attached schema qualifiers are not allowed.")
        name = (table.name or "").strip().lower()
        if not name or (name not in ALLOWED_TABLES and name not in cte_names):
            raise SqlGuardError(f"Table '{name or '?'}' is not in the read-only Review allowlist.")


def _check_functions(tree: exp.Expression) -> None:
    for fn in tree.find_all(exp.Anonymous, exp.Func):
        candidates = {
            str(getattr(fn, "name", "") or "").lower(),
            str(fn.sql_name() if hasattr(fn, "sql_name") else "").lower(),
        }
        blocked = candidates & _FORBIDDEN_FUNCTIONS
        if blocked:
            raise SqlGuardError(f"Function '{next(iter(blocked))}' is not permitted.")


def _enforce_limit(tree: exp.Expression, max_rows: int = MAX_SQL_ROWS) -> exp.Expression:
    limit_node = tree.args.get("limit")
    if isinstance(limit_node, exp.Limit):
        expr = limit_node.expression
        if isinstance(expr, exp.Literal) and expr.is_int and int(expr.this) <= max_rows:
            return tree
    return tree.limit(max_rows)


def validate_readonly_sql(raw_sql: str, *, max_rows: int = MAX_SQL_ROWS) -> str:
    """Validate and normalize a single read-only SQLite SELECT statement via sqlglot AST."""
    cleaned = (raw_sql or "").strip().rstrip(";").strip()
    if not cleaned:
        raise SqlGuardError("SQL query is empty.")
    try:
        statements = sqlglot.parse(cleaned, read="sqlite")
    except sqlglot.errors.ParseError as exc:
        raise SqlGuardError(f"Invalid SQL syntax: {exc}") from None
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SqlGuardError("Only a single SELECT statement is allowed.")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise SqlGuardError("Only SELECT queries are permitted.")
    for forbidden in _FORBIDDEN_NODES:
        if tree.find(forbidden) is not None:
            raise SqlGuardError("Mutating or administrative SQL clauses are not permitted.")
    cte_names = _collect_cte_names(tree)
    _check_tables(tree, cte_names)
    _check_functions(tree)
    bounded = _enforce_limit(tree, max_rows=max_rows)
    return bounded.sql(dialect="sqlite")


def infer_column_format(name: str, values: list[AnalyticsCellValue]) -> AnalyticsColumnFormat:
    """Infer a display format from column name and observed cell values."""
    lower = name.lower()
    if "date" in lower or "day" in lower or "month" in lower:
        return "date"
    if lower.endswith("_usd") or "pnl" in lower or "dollar" in lower:
        return "usd"
    if "pct" in lower or "rate" in lower or "percent" in lower:
        return "percent"
    if lower.endswith("_r") or lower in {"r", "avg_r", "average_r", "total_r", "realized_r", "expectancy_r", "mae_r", "mfe_r"}:
        return "r_multiple"
    non_null = [v for v in values if v is not None]
    if non_null and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null):
        return "number"
    if non_null and all(isinstance(v, str) and _DATE_RE.match(v) for v in non_null):
        return "date"
    return "text"


def humanize_column_label(key: str) -> str:
    """Convert snake_case SQL column aliases into readable headers."""
    label = key.replace("_", " ").strip()
    return label[:1].upper() + label[1:] if label else key


def infer_columns_and_chart(
    col_names: list[str],
    rows: list[dict[str, AnalyticsCellValue]],
    *,
    preferred_view: AnalyticsViewKind | None = None,
) -> tuple[list[AnalyticsColumn], AnalyticsChartSpec | None, AnalyticsViewKind]:
    """Infer typed column metadata and an optional bar/line chart spec from query rows."""
    columns = [
        AnalyticsColumn(
            key=name,
            label=humanize_column_label(name),
            format=infer_column_format(name, [r.get(name) for r in rows[:25]]),
        )
        for name in col_names
    ]
    if len(rows) < 2 or len(columns) < 2:
        return columns, None, "table"
    x_col = columns[0]
    y_col = next((c for c in columns[1:] if c.format in {"r_multiple", "number", "percent", "usd"}), None)
    if y_col is None or x_col.format not in {"text", "date"}:
        return columns, None, "table"
    is_series = x_col.format == "date"
    chart_kind: Literal["bar", "line"] = "line" if (preferred_view == "line" or (preferred_view is None and is_series)) else "bar"
    chart = AnalyticsChartSpec(
        kind=chart_kind,
        x_key=x_col.key,
        y_key=y_col.key,
        y_label=y_col.label,
        y_format=y_col.format,
    )
    if preferred_view == "table":
        return columns, chart, "table"
    if len(rows) <= 24:
        return columns, chart, chart_kind
    return columns, chart, "table"
