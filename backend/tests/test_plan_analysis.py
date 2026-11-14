"""Independent numerical and coverage checks for the engine's analysis evidence."""
from datetime import datetime, timedelta, timezone

import pytest

from services.plan_analysis import completed_bars, compare, indicator_evidence, playbook_evidence, session_bars


def bars(count, start=100):
    day = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return [{"date": (day + timedelta(days=i)).date().isoformat(), "t": int((day + timedelta(days=i)).timestamp()*1000),
             "o": start+i, "c": start+i, "h": start+i+1, "l": start+i-1, "v": 100} for i in range(count)]


def test_indicators_match_hand_calculations_and_refuse_short_history():
    daily, weekly = bars(600), bars(27)
    intraday = [{"h": 11, "l": 9, "c": 10, "v": 100}, {"h": 21, "l": 19, "c": 20, "v": 300}]
    result = indicator_evidence(daily, weekly, intraday)
    assert result["sma_200"]["value"] == 599.5
    assert result["ema_200"]["value"] == pytest.approx(599.5)
    assert result["weekly_ema_9"]["value"] == pytest.approx(122)
    assert result["rsi_14"]["value"] == 100
    assert result["atr_14"]["value"] == 2
    assert result["session_vwap"]["value"] == 17.5
    short = indicator_evidence(daily[:199], weekly[:26])
    assert short["sma_200"]["value"] is None
    assert short["ema_200"]["needs_bars"] == 600
    assert short["weekly_ema_9"]["value"] is None
    assert short["session_vwap"]["value"] is None


def test_completed_bars_exclude_forming_day_week_and_intraday_bar():
    now = datetime(2026, 11, 13, 15, 42, tzinfo=timezone.utc)
    history = {"data": [{"t": int(datetime(2026, 11, day, tzinfo=timezone.utc).timestamp()*1000),
                        "o": 10, "h": 11, "l": 9, "c": 10, "v": 100} for day in (6, 12, 13)]}
    assert [b["date"] for b in completed_bars(history, now)] == ["2026-11-06", "2026-11-12"]
    assert [b["date"] for b in completed_bars(history, now, weekly=True)] == ["2026-11-06"]
    forming = {"data": [{**history["data"][0], "t": int((now - timedelta(minutes=i)).timestamp()*1000)} for i in (2, 7)]}
    assert len(session_bars(forming, now)) == 1


def test_compare_aligns_dates_and_never_substitutes_short_history():
    stock, benchmark = bars(400), bars(400)
    for b in benchmark:
        b["c"] = 100
    result = compare(stock, benchmark)
    one = result["periods"]["1M"]
    first = next(b["c"] for b in stock if b["date"] == one["from"])
    assert one["stock_return"] == pytest.approx((499/first - 1)*100)
    assert one["benchmark_return"] == 0
    assert one["verdict"] == "leading"
    assert result["rs_high"] is True and result["price_high"] is True
    short = compare(stock[-10:], benchmark[-10:])
    assert short["periods"]["1Y"]["status"] == "unavailable"
    assert short["rs_high"] is None
    assert short["rs_line"][-1]["sma_50"] is None


def test_playbooks_keep_unknown_sources_distinct_from_failed_rules():
    daily, weekly = bars(220), bars(30)
    indicators = indicator_evidence(daily, weekly)
    result = {p["id"]: p for p in playbook_evidence(daily, weekly, indicators, posture="healthy")}
    assert len(result) == 5
    assert next(r for r in result["lpb"]["rules"] if r["rule"] == "published_rs")["pass"] is None
    assert next(r for r in result["orb"]["rules"] if r["rule"] == "news_or_earnings_gap")["coverage"] == "unavailable"
    assert result["ath"]["match"] is False
    assert result["orb"]["match"] is not True
