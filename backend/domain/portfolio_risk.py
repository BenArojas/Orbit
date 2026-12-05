"""Pure Polars portfolio risk, exposure, beta, and 60-day correlation calculations."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import polars as pl


@dataclass(frozen=True)
class PositionInput:
    conid: int
    symbol: str
    sector: str
    sector_etf: str | None
    market_value: float
    risk_at_stop: float | None
    protected: bool
    is_option: bool = False


def _returns_frame(series_by_symbol: dict[str, list[dict[str, Any]]]) -> pl.DataFrame | None:
    frames: list[pl.DataFrame] = []
    for sym, bars in series_by_symbol.items():
        if len(bars) < 2:
            continue
        df = (
            pl.DataFrame({
                "date": [str(b["date"]) for b in bars],
                sym: [float(b["c"]) for b in bars],
            })
            .unique(subset=["date"], keep="last")
            .sort("date")
            .with_columns(pl.col(sym).pct_change().alias(sym))
            .drop_nulls()
        )
        if df.height > 0:
            frames.append(df)
    if not frames:
        return None
    joined = frames[0]
    for frame in frames[1:]:
        joined = joined.join(frame, on="date", how="full", coalesce=True)
    return joined.sort("date").tail(60)


def _pair_correlation(ret_df: pl.DataFrame, left: str, right: str, min_obs: int = 15) -> tuple[float | None, int]:
    if left not in ret_df.columns or right not in ret_df.columns:
        return None, 0
    sub = ret_df.select([left, right]).drop_nulls()
    n = sub.height
    if n < min_obs:
        return None, n
    val = sub.select(pl.corr(left, right)).item()
    if val is None or not math.isfinite(float(val)):
        return None, n
    return round(float(val), 4), n


def _beta_to_spy(ret_df: pl.DataFrame | None, symbol: str, spy_col: str = "SPY", min_obs: int = 15) -> float | None:
    if symbol == spy_col:
        return 1.0
    if ret_df is None or symbol not in ret_df.columns or spy_col not in ret_df.columns:
        return None
    sub = ret_df.select([symbol, spy_col]).drop_nulls()
    if sub.height < min_obs:
        return None
    var_spy = sub.select(pl.col(spy_col).var()).item()
    cov_val = sub.select(pl.cov(symbol, spy_col)).item()
    if var_spy is None or cov_val is None or float(var_spy) <= 0:
        return None
    beta = float(cov_val) / float(var_spy)
    return round(beta, 3) if math.isfinite(beta) else None


def _sector_breakdown(
    positions: list[PositionInput],
    denom: float,
    threshold_pct: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not positions or denom <= 0:
        return [], []
    df = pl.DataFrame({
        "sector": [p.sector or "Unknown" for p in positions],
        "sector_etf": [p.sector_etf for p in positions],
        "market_value": [abs(float(p.market_value)) for p in positions],
    })
    agg = (
        df.group_by("sector")
        .agg(
            pl.col("market_value").sum().alias("market_value"),
            pl.col("sector_etf").drop_nulls().first().alias("sector_etf"),
        )
        .sort("market_value", descending=True)
    )
    sectors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for row in agg.iter_rows(named=True):
        weight = round((float(row["market_value"]) / denom) * 100.0, 2)
        entry = {
            "sector": row["sector"],
            "sector_etf": row["sector_etf"],
            "market_value": round(float(row["market_value"]), 2),
            "weight_pct": weight,
            "warning": weight > threshold_pct,
        }
        sectors.append(entry)
        if entry["warning"]:
            warnings.append(entry)
    return sectors, warnings


def _correlation_matrix(ret_df: pl.DataFrame | None, symbols: list[str]) -> dict[str, dict[str, float | None]]:
    matrix: dict[str, dict[str, float | None]] = {}
    unique = list(dict.fromkeys(symbols))
    for left in unique:
        matrix[left] = {}
        for right in unique:
            if left == right:
                matrix[left][right] = 1.0
            elif ret_df is None:
                matrix[left][right] = None
            else:
                corr, _ = _pair_correlation(ret_df, left, right)
                matrix[left][right] = corr
    return matrix


def _spy_summary(move_1pct: float | None) -> str:
    if move_1pct is None:
        return "SPY beta-weighted exposure needs daily bars for SPY and open positions."
    sign = "-" if move_1pct >= 0 else "+"
    return f"If SPY drops 1%, your account moves roughly {sign}${abs(move_1pct):,.0f}."


def _position_rows_and_beta(
    positions: list[PositionInput],
    ret_df: pl.DataFrame | None,
) -> tuple[list[dict[str, Any]], float, bool]:
    rows: list[dict[str, Any]] = []
    beta_dollars = 0.0
    any_beta = False
    for p in positions:
        beta = _beta_to_spy(ret_df, p.symbol)
        if beta is not None:
            beta_dollars += float(p.market_value) * beta
            any_beta = True
        rows.append({
            "conid": p.conid, "symbol": p.symbol, "sector": p.sector or "Unknown",
            "market_value": round(float(p.market_value), 2),
            "risk_at_stop": round(float(p.risk_at_stop), 2) if p.risk_at_stop is not None else None,
            "protected": p.protected, "beta_to_spy": beta,
        })
    return rows, beta_dollars, any_beta


def compute_portfolio_risk(
    positions: list[PositionInput],
    bars_by_symbol: dict[str, list[dict[str, Any]]],
    *,
    account_value: float | None,
    as_of: str,
    sector_threshold_pct: float = 30.0,
    include_matrix: bool = False,
) -> dict[str, Any]:
    """Compute portfolio heat, sector concentration, SPY beta exposure, and optional matrix."""
    ret_df = _returns_frame(bars_by_symbol)
    total_heat = sum(max(0.0, float(p.risk_at_stop)) for p in positions if p.risk_at_stop is not None)
    unprotected = sum(1 for p in positions if not p.protected and not p.is_option)
    heat_pct = round((total_heat / account_value) * 100.0, 2) if account_value and account_value > 0 else None
    denom = account_value if (account_value and account_value > 0) else sum(abs(float(p.market_value)) for p in positions)
    sectors, warnings = _sector_breakdown(positions, denom, sector_threshold_pct)
    pos_rows, beta_dollars, any_beta = _position_rows_and_beta(positions, ret_df)
    move_1pct = round(beta_dollars * 0.01, 2) if any_beta else None
    matrix = _correlation_matrix(ret_df, [p.symbol for p in positions]) if include_matrix else None
    return {
        "as_of": as_of,
        "account_value": round(float(account_value), 2) if account_value is not None else None,
        "total_heat_dollars": round(total_heat, 2), "total_heat_pct_nlv": heat_pct,
        "unprotected_positions": unprotected,
        "spy_beta_weighted_dollars": round(beta_dollars, 2) if any_beta else None,
        "spy_1pct_move_dollars": move_1pct, "spy_1pct_summary": _spy_summary(move_1pct),
        "sector_concentration_threshold_pct": sector_threshold_pct,
        "sector_warnings": warnings, "sectors": sectors, "positions": pos_rows,
        "correlation_matrix": matrix,
    }


def compute_plan_correlation(
    candidate_conid: int,
    candidate_symbol: str,
    held_symbols: list[tuple[int, str] | tuple[int, str, int]],
    bars_by_symbol: dict[str, list[dict[str, Any]]],
    *,
    threshold: float = 0.75,
    candidate_direction: int = 1,
) -> dict[str, Any]:
    """Compute 60-day direction-adjusted return correlation between a candidate stock and held positions."""
    ret_df = _returns_frame(bars_by_symbol)
    matches: list[dict[str, Any]] = []
    if ret_df is not None and candidate_symbol in ret_df.columns:
        for entry in held_symbols:
            held_conid, held_sym = int(entry[0]), str(entry[1])
            held_dir = int(entry[2]) if len(entry) > 2 else 1
            if held_conid == candidate_conid or held_sym == candidate_symbol:
                continue
            corr, n = _pair_correlation(ret_df, candidate_symbol, held_sym)
            if corr is not None:
                signed_corr = round(corr * candidate_direction * held_dir, 4)
                matches.append({"conid": held_conid, "symbol": held_sym, "correlation_60d": signed_corr, "shared_sessions": n})
    matches.sort(key=lambda m: m["correlation_60d"], reverse=True)
    flagged = [m for m in matches if m["correlation_60d"] > threshold]
    top = flagged[0] if flagged else (matches[0] if matches else None)
    summary = (
        f"{candidate_symbol} moves closely with {top['symbol']} (60-day correlation {top['correlation_60d']:.2f} > {threshold:.2f}). Adding both doubles similar market risk."
        if flagged and top is not None else None
    )
    return {
        "conid": candidate_conid, "symbol": candidate_symbol, "threshold": threshold,
        "has_warning": bool(flagged), "highest_match": top, "matches": matches, "summary": summary,
    }
