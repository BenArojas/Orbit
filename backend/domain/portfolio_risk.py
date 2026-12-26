"""Pure Python/NumPy portfolio risk, exposure, beta, and 60-day correlation calculations."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

_MIN_CORR_OBS = 15
_WINDOW_DAYS = 60
_REL_VAR_TOL = 1e-24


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


@dataclass(frozen=True)
class _ReturnsMatrix:
    index_by_symbol: dict[str, int]
    values: np.ndarray
    finite_mask: np.ndarray
    centered: np.ndarray
    mean_sq: np.ndarray


def _symbol_returns(bars: list[dict[str, Any]]) -> dict[str, float] | None:
    if len(bars) < 2:
        return None
    by_date: dict[str, float] = {}
    for bar in bars:
        by_date[str(bar["date"])] = float(bar["c"])
    dates = sorted(by_date.keys())
    if len(dates) < 2:
        return None
    returns: dict[str, float] = {}
    prev_close = by_date[dates[0]]
    for d in dates[1:]:
        close = by_date[d]
        if prev_close != 0.0 and math.isfinite(prev_close) and math.isfinite(close):
            ret = (close - prev_close) / prev_close
            if math.isfinite(ret):
                returns[d] = ret
        prev_close = close
    return returns or None


def _build_returns_matrix(
    series_by_symbol: dict[str, list[dict[str, Any]]],
    *,
    window_days: int = _WINDOW_DAYS,
) -> _ReturnsMatrix | None:
    per_sym: dict[str, dict[str, float]] = {}
    all_dates: set[str] = set()
    for sym, bars in series_by_symbol.items():
        rets = _symbol_returns(bars)
        if rets is not None:
            per_sym[sym] = rets
            all_dates.update(rets.keys())
    if not per_sym or not all_dates:
        return None
    window_dates = sorted(all_dates)[-window_days:]
    date_idx = {d: row for row, d in enumerate(window_dates)}
    symbols = list(per_sym.keys())
    values = np.full((len(window_dates), len(symbols)), np.nan, dtype=np.float64)
    for col, sym in enumerate(symbols):
        for d, ret in per_sym[sym].items():
            row = date_idx.get(d)
            if row is not None:
                values[row, col] = ret
    return _finalize_returns_matrix({sym: i for i, sym in enumerate(symbols)}, values)


def _finalize_returns_matrix(index_by_symbol: dict[str, int], values: np.ndarray) -> _ReturnsMatrix:
    finite_bool = np.isfinite(values)
    finite_mask = finite_bool.astype(np.float64)
    safe_values = np.where(finite_bool, values, 0.0)
    counts = finite_mask.sum(axis=0)
    means = np.divide(safe_values.sum(axis=0), counts, out=np.zeros_like(counts), where=counts > 0.0)
    centered = np.where(finite_bool, values - means, 0.0)
    return _ReturnsMatrix(
        index_by_symbol=index_by_symbol,
        values=values,
        finite_mask=finite_mask,
        centered=centered,
        mean_sq=means * means,
    )


def _pairwise_corr_arrays(
    mat: _ReturnsMatrix,
    indices: list[int],
    min_obs: int = _MIN_CORR_OBS,
) -> tuple[np.ndarray, np.ndarray]:
    m = mat.finite_mask[:, indices]
    z = mat.centered[:, indices]
    z2 = z * z
    # Apple Accelerate BLAS on macOS can emit spurious FPE flags for small dgemm calls.
    with np.errstate(divide="ignore", over="ignore", invalid="ignore"):
        n = m.T @ m
        sum_x = z.T @ m
        sum_xy = z.T @ z
        sum_x2 = z2.T @ m
    sum_y = sum_x.T
    sum_y2 = sum_x2.T
    num = n * sum_xy - sum_x * sum_y
    den_x = n * sum_x2 - sum_x * sum_x
    den_y = n * sum_y2 - sum_y * sum_y
    n2_tol = (n * n) * _REL_VAR_TOL
    msq = mat.mean_sq[indices]
    valid_x = den_x > (n2_tol * msq[:, None])
    valid_y = den_y > (n2_tol * msq[None, :])
    den = np.sqrt(np.maximum(den_x, 0.0) * np.maximum(den_y, 0.0))
    valid = (n >= min_obs) & valid_x & valid_y & (den > 0.0) & np.isfinite(num) & np.isfinite(den)
    corr = np.full(n.shape, np.nan, dtype=np.float64)
    np.divide(num, den, out=corr, where=valid)
    return np.where(valid, np.clip(corr, -1.0, 1.0), np.nan), n


def _correlation_against_candidate(
    mat: _ReturnsMatrix,
    cand_idx: int,
    held_indices: list[int],
    min_obs: int = _MIN_CORR_OBS,
) -> tuple[np.ndarray, np.ndarray]:
    both = mat.finite_mask[:, cand_idx : cand_idx + 1] * mat.finite_mask[:, held_indices]
    n = both.sum(axis=0)
    zc = mat.centered[:, cand_idx : cand_idx + 1] * both
    zh = mat.centered[:, held_indices] * both
    sum_c = zc.sum(axis=0)
    sum_h = zh.sum(axis=0)
    sum_ch = (zc * zh).sum(axis=0)
    den_c = n * (zc * zc).sum(axis=0) - sum_c * sum_c
    den_h = n * (zh * zh).sum(axis=0) - sum_h * sum_h
    num = n * sum_ch - sum_c * sum_h
    n2_tol = (n * n) * _REL_VAR_TOL
    valid_c = den_c > (n2_tol * mat.mean_sq[cand_idx])
    valid_h = den_h > (n2_tol * mat.mean_sq[held_indices])
    den = np.sqrt(np.maximum(den_c, 0.0) * np.maximum(den_h, 0.0))
    valid = (n >= min_obs) & valid_c & valid_h & (den > 0.0) & np.isfinite(num) & np.isfinite(den)
    corr = np.full(n.shape, np.nan, dtype=np.float64)
    np.divide(num, den, out=corr, where=valid)
    return np.where(valid, np.clip(corr, -1.0, 1.0), np.nan), n


def _beta_map_to_spy(
    mat: _ReturnsMatrix | None,
    symbols: list[str],
    spy_col: str = "SPY",
    min_obs: int = _MIN_CORR_OBS,
) -> dict[str, float | None]:
    unique = list(dict.fromkeys(symbols))
    result: dict[str, float | None] = {sym: (1.0 if sym == spy_col else None) for sym in unique}
    if mat is None or spy_col not in mat.index_by_symbol:
        return result
    target_syms = [s for s in unique if s != spy_col and s in mat.index_by_symbol]
    if not target_syms:
        return result
    spy_idx = mat.index_by_symbol[spy_col]
    sym_idxs = [mat.index_by_symbol[s] for s in target_syms]
    both = mat.finite_mask[:, sym_idxs] * mat.finite_mask[:, spy_idx : spy_idx + 1]
    n = both.sum(axis=0)
    sy = np.where(both > 0.0, mat.values[:, spy_idx : spy_idx + 1], 0.0)
    sx = np.where(both > 0.0, mat.values[:, sym_idxs], 0.0)
    mean_y = np.divide(sy.sum(axis=0), n, out=np.zeros_like(n), where=n > 0.0)
    mean_x = np.divide(sx.sum(axis=0), n, out=np.zeros_like(n), where=n > 0.0)
    dy = np.where(both > 0.0, mat.values[:, spy_idx : spy_idx + 1] - mean_y, 0.0)
    dx = np.where(both > 0.0, mat.values[:, sym_idxs] - mean_x, 0.0)
    sum_dy2 = (dy * dy).sum(axis=0)
    sum_dxdy = (dx * dy).sum(axis=0)
    tol = n * _REL_VAR_TOL * mat.mean_sq[spy_idx]
    for i, sym in enumerate(target_syms):
        if n[i] >= min_obs and sum_dy2[i] > tol[i] and math.isfinite(float(sum_dxdy[i])):
            beta = float(sum_dxdy[i] / sum_dy2[i])
            if math.isfinite(beta):
                result[sym] = round(beta, 3)
    return result


def _sector_breakdown(
    positions: list[PositionInput],
    denom: float,
    threshold_pct: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not positions or denom <= 0:
        return [], []
    totals: dict[str, float] = {}
    etfs: dict[str, str | None] = {}
    for p in positions:
        sector = p.sector or "Unknown"
        totals[sector] = totals.get(sector, 0.0) + abs(float(p.market_value))
        if sector not in etfs or (etfs[sector] is None and p.sector_etf is not None):
            etfs[sector] = p.sector_etf
    ordered = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    sectors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for sector, mv in ordered:
        weight = round((mv / denom) * 100.0, 2)
        entry = {
            "sector": sector,
            "sector_etf": etfs.get(sector),
            "market_value": round(mv, 2),
            "weight_pct": weight,
            "warning": weight > threshold_pct,
        }
        sectors.append(entry)
        if entry["warning"]:
            warnings.append(entry)
    return sectors, warnings


def _correlation_matrix(
    mat: _ReturnsMatrix | None,
    symbols: list[str],
) -> dict[str, dict[str, float | None]]:
    unique = list(dict.fromkeys(symbols))
    matrix: dict[str, dict[str, float | None]] = {
        left: {right: (1.0 if left == right else None) for right in unique}
        for left in unique
    }
    if mat is None:
        return matrix
    present = [s for s in unique if s in mat.index_by_symbol]
    if len(present) < 2:
        return matrix
    corr, _ = _pairwise_corr_arrays(mat, [mat.index_by_symbol[s] for s in present])
    k = len(present)
    for i in range(k):
        left = present[i]
        for j in range(i + 1, k):
            val = float(corr[i, j])
            if math.isfinite(val):
                rounded = round(val, 4)
                right = present[j]
                matrix[left][right] = rounded
                matrix[right][left] = rounded
    return matrix


def _spy_summary(move_1pct: float | None) -> str:
    if move_1pct is None:
        return "SPY beta-weighted exposure needs daily bars for SPY and open positions."
    sign = "-" if move_1pct >= 0 else "+"
    return f"If SPY drops 1%, your account moves roughly {sign}${abs(move_1pct):,.0f}."


def _position_rows_and_beta(
    positions: list[PositionInput],
    mat: _ReturnsMatrix | None,
) -> tuple[list[dict[str, Any]], float, bool]:
    betas = _beta_map_to_spy(mat, [p.symbol for p in positions])
    rows: list[dict[str, Any]] = []
    beta_dollars = 0.0
    any_beta = False
    for p in positions:
        beta = betas.get(p.symbol)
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
    mat = _build_returns_matrix(bars_by_symbol)
    total_heat = sum(max(0.0, float(p.risk_at_stop)) for p in positions if p.risk_at_stop is not None)
    unprotected = sum(1 for p in positions if not p.protected and not p.is_option)
    heat_pct = round((total_heat / account_value) * 100.0, 2) if account_value and account_value > 0 else None
    denom = account_value if (account_value and account_value > 0) else sum(abs(float(p.market_value)) for p in positions)
    sectors, warnings = _sector_breakdown(positions, denom, sector_threshold_pct)
    pos_rows, beta_dollars, any_beta = _position_rows_and_beta(positions, mat)
    move_1pct = round(beta_dollars * 0.01, 2) if any_beta else None
    matrix = _correlation_matrix(mat, [p.symbol for p in positions]) if include_matrix else None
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


def _plan_correlation_matches(
    mat: _ReturnsMatrix | None,
    candidate_conid: int,
    candidate_symbol: str,
    held_symbols: list[tuple[int, str] | tuple[int, str, int]],
    candidate_direction: int,
) -> list[dict[str, Any]]:
    if mat is None or candidate_symbol not in mat.index_by_symbol:
        return []
    eligible: list[tuple[int, str, int, int]] = []
    for entry in held_symbols:
        held_conid, held_sym = int(entry[0]), str(entry[1])
        held_dir = int(entry[2]) if len(entry) > 2 else 1
        if held_conid == candidate_conid or held_sym == candidate_symbol:
            continue
        idx = mat.index_by_symbol.get(held_sym)
        if idx is not None:
            eligible.append((held_conid, held_sym, held_dir, idx))
    if not eligible:
        return []
    corr, counts = _correlation_against_candidate(
        mat, mat.index_by_symbol[candidate_symbol], [e[3] for e in eligible]
    )
    matches: list[dict[str, Any]] = []
    for i, (held_conid, held_sym, held_dir, _) in enumerate(eligible):
        val = float(corr[i])
        if math.isfinite(val):
            signed_corr = round(round(val, 4) * candidate_direction * held_dir, 4)
            matches.append({
                "conid": held_conid, "symbol": held_sym,
                "correlation_60d": signed_corr, "shared_sessions": int(counts[i]),
            })
    matches.sort(key=lambda m: m["correlation_60d"], reverse=True)
    return matches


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
    mat = _build_returns_matrix(bars_by_symbol)
    matches = _plan_correlation_matches(mat, candidate_conid, candidate_symbol, held_symbols, candidate_direction)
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
