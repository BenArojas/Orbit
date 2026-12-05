"""Unit tests for Track 4 Polars Portfolio Risk, Exposure, Beta, and Correlation Lens."""
from __future__ import annotations

from datetime import date, timedelta

from domain.portfolio_risk import PositionInput, compute_plan_correlation, compute_portfolio_risk


def _synthetic_bars(returns: list[float], start_price: float = 100.0) -> list[dict]:
    day = date(2026, 8, 1)
    price = start_price
    bars = [{"date": day.isoformat(), "c": round(price, 4)}]
    for r in returns:
        day += timedelta(days=1)
        price *= (1.0 + r)
        bars.append({"date": day.isoformat(), "c": round(price, 4)})
    return bars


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
