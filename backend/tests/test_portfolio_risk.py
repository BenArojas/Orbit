"""Unit tests for NumPy Portfolio Risk, Exposure, Beta, and Correlation Lens."""
from __future__ import annotations

import asyncio
import math
import random
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from domain.portfolio_risk import PositionInput, compute_plan_correlation, compute_portfolio_risk
from services.portfolio_risk import build_plan_correlation_warning, build_portfolio_risk_snapshot


def _synthetic_bars(returns: list[float], start_price: float = 100.0) -> list[dict]:
    day = date(2026, 8, 1)
    price = start_price
    bars = [{"date": day.isoformat(), "c": round(price, 4)}]
    for r in returns:
        day += timedelta(days=1)
        price *= (1.0 + r)
        bars.append({"date": day.isoformat(), "c": round(price, 4)})
    return bars


def _reference_pair_corr(rets_a: dict[str, float], rets_b: dict[str, float], min_obs: int = 15) -> tuple[float | None, int]:
    shared = sorted(set(rets_a) & set(rets_b))
    n = len(shared)
    if n < min_obs:
        return None, n
    xs = [rets_a[d] for d in shared]
    ys = [rets_b[d] for d in shared]
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = sum((x - mx) ** 2 for x in xs)
    dy = sum((y - my) ** 2 for y in ys)
    if dx <= 0.0 or dy <= 0.0:
        return None, n
    return round(num / math.sqrt(dx * dy), 4), n


def _bars_to_return_map(bars: list[dict], window_dates: set[str]) -> dict[str, float]:
    by_date = {str(b["date"]): float(b["c"]) for b in bars}
    dates = sorted(by_date)
    out: dict[str, float] = {}
    for prev_d, cur_d in zip(dates, dates[1:]):
        if by_date[prev_d] != 0.0 and cur_d in window_dates:
            out[cur_d] = (by_date[cur_d] - by_date[prev_d]) / by_date[prev_d]
    return out


def test_portfolio_risk_heat_sector_warning_and_spy_beta():
    spy_rets = [0.01 if i % 2 == 0 else -0.008 for i in range(40)]
    nvda_rets = [r * 1.5 for r in spy_rets]   # beta = 1.5
    aapl_rets = [r * 1.0 for r in spy_rets]   # beta = 1.0

    positions = [
        PositionInput(conid=1, symbol="NVDA", sector="Technology", sector_etf="XLK", market_value=20_000, risk_at_stop=600, protected=True),
        PositionInput(conid=2, symbol="AAPL", sector="Technology", sector_etf="XLK", market_value=15_000, risk_at_stop=400, protected=True),
        PositionInput(conid=3, symbol="XOM", sector="Energy", sector_etf="XLE", market_value=5_000, risk_at_stop=None, protected=False),
    ]
    bars = {
        "SPY": _synthetic_bars(spy_rets),
        "NVDA": _synthetic_bars(nvda_rets),
        "AAPL": _synthetic_bars(aapl_rets),
    }

    res = compute_portfolio_risk(positions, bars, account_value=100_000, as_of="2026-12-05T15:00:00Z", include_matrix=True)
    assert res["total_heat_dollars"] == 1000.0
    assert res["total_heat_pct_nlv"] == 1.0
    assert res["unprotected_positions"] == 1
    assert len(res["sector_warnings"]) == 1
    assert res["sector_warnings"][0]["sector"] == "Technology"
    assert res["sector_warnings"][0]["weight_pct"] == 35.0
    # Beta-weighted dollars: 20,000 * 1.5 + 15,000 * 1.0 = 45,000 -> 1% SPY move = $450
    assert abs(res["spy_1pct_move_dollars"] - 450.0) < 2.0
    assert "If SPY drops 1%" in res["spy_1pct_summary"]
    assert res["correlation_matrix"]["NVDA"]["AAPL"] > 0.99


def test_plan_correlation_warns_above_075():
    base = [0.012 if i % 3 == 0 else -0.006 for i in range(45)]
    cand = [r * 1.1 for r in base]
    uncorr = [0.01 if (i // 2) % 2 == 0 else -0.01 for i in range(45)]
    bars = {
        "AMD": _synthetic_bars(cand),
        "NVDA": _synthetic_bars(base),
        "JNJ": _synthetic_bars(uncorr),
    }
    res = compute_plan_correlation(10, "AMD", [(1, "NVDA"), (2, "JNJ")], bars, threshold=0.75)
    assert res["has_warning"] is True
    assert res["highest_match"]["symbol"] == "NVDA"
    assert res["highest_match"]["correlation_60d"] > 0.95
    assert "NVDA" in res["summary"]

    # Opposite direction (long draft vs short holding) cancels same-direction risk
    res_opp = compute_plan_correlation(10, "AMD", [(1, "NVDA", -1)], bars, threshold=0.75, candidate_direction=1)
    assert res_opp["has_warning"] is False


def test_holding_spy_does_not_crash_polars_beta():
    spy_rets = [0.01 if i % 2 == 0 else -0.008 for i in range(40)]
    positions = [
        PositionInput(conid=756733, symbol="SPY", sector="Broad Market", sector_etf="SPY", market_value=10_000, risk_at_stop=200, protected=True),
    ]
    res = compute_portfolio_risk(positions, {"SPY": _synthetic_bars(spy_rets)}, account_value=50_000, as_of="2026-12-05T15:00:00Z")
    assert res["positions"][0]["beta_to_spy"] == 1.0
    assert res["spy_1pct_move_dollars"] == 100.0


def test_pairwise_nan_masking_and_min_obs_threshold():
    start = date(2026, 8, 1)
    dates = [(start + timedelta(days=i)).isoformat() for i in range(50)]
    rng = random.Random(7)
    base = [rng.gauss(0.0, 0.015) for _ in range(49)]
    full_a = [{"date": dates[0], "c": 100.0}]
    for d, r in zip(dates[1:], base):
        full_a.append({"date": d, "c": round(full_a[-1]["c"] * (1.0 + r), 4)})
    # B drops every 3rd bar (~33 remaining); C only overlaps 12 bars with A (<15 min_obs)
    bars_b = [full_a[0], *[b for i, b in enumerate(full_a[1:], 1) if i % 3 != 0]]
    bars_c = full_a[:13]
    positions = [
        PositionInput(conid=1, symbol="AAA", sector="Tech", sector_etf="XLK", market_value=10_000, risk_at_stop=100, protected=True),
        PositionInput(conid=2, symbol="BBB", sector="Tech", sector_etf="XLK", market_value=10_000, risk_at_stop=100, protected=True),
        PositionInput(conid=3, symbol="CCC", sector="Tech", sector_etf="XLK", market_value=10_000, risk_at_stop=100, protected=True),
    ]
    bars = {"SPY": full_a, "AAA": full_a, "BBB": bars_b, "CCC": bars_c}
    res = compute_portfolio_risk(positions, bars, account_value=100_000, as_of="2026-12-05T15:00:00Z", include_matrix=True)
    matrix = res["correlation_matrix"]
    assert matrix["AAA"]["CCC"] is None
    assert matrix["CCC"]["AAA"] is None
    assert matrix["CCC"]["CCC"] == 1.0
    assert matrix["AAA"]["BBB"] is not None
    assert matrix["AAA"]["BBB"] == matrix["BBB"]["AAA"]
    betas = {p["symbol"]: p["beta_to_spy"] for p in res["positions"]}
    assert betas["AAA"] == 1.0
    assert betas["CCC"] is None


def test_duplicate_dates_keep_last_and_zero_variance_returns_none():
    start = date(2026, 8, 1)
    dates = [(start + timedelta(days=i)).isoformat() for i in range(30)]
    spy_rets = [0.01 if i % 2 == 0 else -0.008 for i in range(29)]
    spy_bars = _synthetic_bars(spy_rets)
    dup_bars = list(spy_bars)
    # Insert bogus earlier entry for same date; keep-last must discard it.
    dup_bars.insert(10, {"date": spy_bars[10]["date"], "c": 9999.0})
    const_px = [{"date": d, "c": 50.0} for d in dates]
    compound_const = [{"date": d, "c": 100.0 * (1.01 ** i)} for i, d in enumerate(dates)]
    zero_div = list(spy_bars)
    zero_div[5] = {"date": spy_bars[5]["date"], "c": 0.0}

    positions = [
        PositionInput(conid=1, symbol="DUP", sector="Tech", sector_etf="XLK", market_value=10_000, risk_at_stop=100, protected=True),
        PositionInput(conid=2, symbol="FLAT", sector="Cash", sector_etf=None, market_value=10_000, risk_at_stop=None, protected=False),
        PositionInput(conid=3, symbol="COMP", sector="Bond", sector_etf="BND", market_value=10_000, risk_at_stop=None, protected=False),
        PositionInput(conid=4, symbol="ZDIV", sector="Tech", sector_etf="XLK", market_value=10_000, risk_at_stop=None, protected=False),
    ]
    bars = {"SPY": spy_bars, "DUP": dup_bars, "FLAT": const_px, "COMP": compound_const, "ZDIV": zero_div}
    res = compute_portfolio_risk(positions, bars, account_value=100_000, as_of="2026-12-05T15:00:00Z", include_matrix=True)
    betas = {p["symbol"]: p["beta_to_spy"] for p in res["positions"]}
    assert betas["DUP"] == 1.0
    assert betas["FLAT"] == 0.0
    assert betas["COMP"] == 0.0
    matrix = res["correlation_matrix"]
    assert matrix["DUP"]["FLAT"] is None
    assert matrix["DUP"]["COMP"] is None
    assert matrix["FLAT"]["FLAT"] == 1.0
    assert matrix["COMP"]["COMP"] == 1.0
    assert matrix["ZDIV"]["ZDIV"] == 1.0


def test_large_100_position_matrix_accuracy_and_symmetry():
    rng = random.Random(42)
    start = date(2025, 1, 2)
    dates = [(start + timedelta(days=i)).isoformat() for i in range(90)]
    spy_rets = [rng.gauss(0.0005, 0.012) for _ in range(89)]
    bars: dict[str, list[dict]] = {"SPY": _synthetic_bars(spy_rets)}
    positions: list[PositionInput] = []
    for i in range(100):
        sym = f"S{i:03d}"
        beta = rng.uniform(0.5, 1.8)
        rets = [beta * r + rng.gauss(0.0, 0.01) for r in spy_rets]
        raw = _synthetic_bars(rets, start_price=rng.uniform(20, 300))
        bars[sym] = [raw[0], *[b for k, b in enumerate(raw[1:], 1) if (i % 7 != 0 or k % 5 != 0)]]
        positions.append(PositionInput(
            conid=100 + i, symbol=sym, sector=f"SEC{i % 5}", sector_etf="XLK",
            market_value=5_000.0, risk_at_stop=100.0, protected=True,
        ))
    res = compute_portfolio_risk(positions, bars, account_value=500_000, as_of="2026-12-05T15:00:00Z", include_matrix=True)
    matrix = res["correlation_matrix"]
    all_dates = sorted({b["date"] for seq in bars.values() for b in seq[1:]})[-60:]
    ret_maps = {sym: _bars_to_return_map(seq, set(all_dates)) for sym, seq in bars.items()}
    syms = [p.symbol for p in positions]
    assert len(matrix) == 100
    for i, s1 in enumerate(syms):
        assert matrix[s1][s1] == 1.0
        for s2 in syms[i + 1 :]:
            assert matrix[s1][s2] == matrix[s2][s1]
    # Spot-check 25 diverse pairs (including sparse symbols) against pure-Python reference
    for i in range(0, 100, 20):
        for j in range(i + 1, 100, 21):
            exp, _ = _reference_pair_corr(ret_maps[syms[i]], ret_maps[syms[j]])
            got = matrix[syms[i]][syms[j]]
            assert (exp is None and got is None) or abs(got - exp) <= 1e-4


def test_sector_breakdown_first_etf_and_fallback_denom():
    positions = [
        PositionInput(conid=1, symbol="A", sector="Tech", sector_etf=None, market_value=-20_000, risk_at_stop=None, protected=False),
        PositionInput(conid=2, symbol="B", sector="Tech", sector_etf="XLK", market_value=10_000, risk_at_stop=100, protected=True),
        PositionInput(conid=3, symbol="C", sector="Health", sector_etf="XLV", market_value=10_000, risk_at_stop=100, protected=True),
    ]
    res = compute_portfolio_risk(positions, {}, account_value=None, as_of="2026-12-05T15:00:00Z", include_matrix=True)
    assert res["total_heat_pct_nlv"] is None
    assert res["sectors"][0]["sector"] == "Tech"
    assert res["sectors"][0]["sector_etf"] == "XLK"
    assert res["sectors"][0]["market_value"] == 30_000.0
    assert res["sectors"][0]["weight_pct"] == 75.0
    assert res["correlation_matrix"]["A"]["B"] is None
    assert res["correlation_matrix"]["A"]["A"] == 1.0


def test_service_offloads_compute_to_thread():
    spy_rets = [0.01 if i % 2 == 0 else -0.008 for i in range(30)]
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    db_bars = [{"t": now_ms - (30 - i) * 86_400_000, "c": b["c"]} for i, b in enumerate(_synthetic_bars(spy_rets))]
    pos = SimpleNamespace(conid=1, symbol="NVDA", position=10, market_price=100.0, avg_cost=95.0, market_value=1000.0, sec_type="STK")
    recon = SimpleNamespace(positions=[pos], open_orders=[])

    class FakeAdapter:
        def is_connected(self): return True
        def get_reconciliation(self): return recon
        async def entry_account_snapshot(self): return {"summary": {"NetLiquidation": {"value": "50000"}}}

    class FakeDB:
        async def load_daily_bars(self, _conid): return SimpleNamespace(bars=db_bars, last_bar_date=datetime.now(timezone.utc).date().isoformat())
        async def get_cached_contract_metadata(self, _conid): return {"symbol": "NVDA", "sector": "Tech", "sector_etf": "XLK"}
        async def find_cached_us_stock(self, sym): return {"conid": 756733} if sym == "SPY" else None

    calls: list[str] = []
    real_to_thread = asyncio.to_thread

    async def spy_to_thread(fn, *args, **kwargs):
        calls.append(fn.__name__)
        return await real_to_thread(fn, *args, **kwargs)

    async def run():
        with patch("services.portfolio_risk.asyncio.to_thread", side_effect=spy_to_thread):
            await build_portfolio_risk_snapshot(FakeAdapter(), FakeDB(), include_matrix=True)
            await build_plan_correlation_warning(FakeAdapter(), FakeDB(), 1)

    asyncio.run(run())
    assert calls == ["compute_portfolio_risk", "compute_plan_correlation"]


def test_plan_correlation_edge_cases_shared_sessions_and_zero_var():
    rng = random.Random(11)
    base_rets = [rng.gauss(0.0, 0.015) for _ in range(30)]
    cand_bars = _synthetic_bars(base_rets)
    dup_bars = list(cand_bars)
    dup_bars.insert(12, {"date": cand_bars[12]["date"], "c": 5000.0})
    short_bars = cand_bars[:12]  # 11 returns < 15 min_obs
    flat_bars = [{"date": b["date"], "c": 50.0} for b in cand_bars]
    bars = {"CAND": cand_bars, "DUP": dup_bars, "SHORT": short_bars, "FLAT": flat_bars}
    held = [(2, "DUP", 1), (3, "SHORT", 1), (4, "FLAT", 1), (1, "CAND", 1)]
    res = compute_plan_correlation(1, "CAND", held, bars, threshold=0.75)
    assert len(res["matches"]) == 1
    assert res["matches"][0]["symbol"] == "DUP"
    assert res["matches"][0]["correlation_60d"] == 1.0
    assert res["matches"][0]["shared_sessions"] == 30
    assert res["has_warning"] is True
