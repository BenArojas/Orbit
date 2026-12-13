"""Completed-bar evidence for Phase 2 indicators, Compare, and playbooks."""
import calendar
import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import exchange_calendars as xcals

from services.indicators import IndicatorService

ET = ZoneInfo("America/New_York")
from models.plan_engine import PlaybookSettings

DEFAULT_PLAYBOOKS = PlaybookSettings().model_dump()


def recent_completed_sessions(now: datetime, count: int) -> list[str]:
    exchange = xcals.get_calendar("XNYS")
    today = now.astimezone(ET).date()
    sessions = exchange.sessions_in_range(today - timedelta(days=count * 2 + 10), today)
    if len(sessions) and exchange.session_close(sessions[-1]).to_pydatetime() > now:
        sessions = sessions[:-1]
    return [day.date().isoformat() for day in sessions[-count:]]


def completed_bars(history, now, *, weekly=False):
    exchange = xcals.get_calendar("XNYS")
    bars = []
    for row in history.get("data", []):
        stamp = datetime.fromtimestamp(row["t"] / 1000, timezone.utc)
        day = stamp.date()
        if not all(isinstance(row.get(k), (int, float)) and math.isfinite(row[k]) for k in ("o", "h", "l", "c", "v")):
            continue
        if min(row[k] for k in ("o", "h", "l", "c")) <= 0 or row["v"] < 0 or row["h"] < max(row["o"], row["c"], row["l"]) or row["l"] > min(row["o"], row["c"]):
            continue
        if weekly:
            start = day - timedelta(days=day.weekday())
            sessions = exchange.sessions_in_range(start, start + timedelta(days=6))
            if len(sessions) == 0 or exchange.session_close(sessions[-1]).to_pydatetime() > now:
                continue
        elif not exchange.is_session(day) or exchange.session_close(day).to_pydatetime() > now:
            continue
        bars.append({**row, "date": day.isoformat()})
    return sorted({b["date"]: b for b in bars}.values(), key=lambda b: b["date"])


def session_bars(history, now):
    result = []
    for row in history.get("data", []):
        at = datetime.fromtimestamp(row["t"] / 1000, timezone.utc)
        if at.astimezone(ET).date() != now.astimezone(ET).date() or at + timedelta(minutes=5) > now:
            continue
        if all(isinstance(row.get(k), (int, float)) and math.isfinite(row[k]) and row[k] >= 0 for k in ("o", "h", "l", "c", "v")) and row["c"] > 0:
            result.append(row)
    return sorted({b["t"]: b for b in result}.values(), key=lambda b: b["t"])


def measure(value, needed, actual):
    return {"value": value if actual >= needed else None, "needs_bars": needed, "has_bars": actual,
            "status": "available" if actual >= needed and value is not None else "unavailable"}


def indicator_evidence(daily, weekly, intraday=()):
    closes = [r["c"] for r in daily]
    weeks = [r["c"] for r in weekly]
    out = {}
    for period in (9, 21, 50, 200):
        series = IndicatorService.ema_series(closes, period) if len(closes) >= 3 * period else []
        out[f"ema_{period}"] = measure(series[-1] if series else None, 3 * period, len(closes))
    for period in (50, 200):
        out[f"sma_{period}"] = measure(sum(closes[-period:]) / period if len(closes) >= period else None, period, len(closes))
    for period in (8, 9):
        series = IndicatorService.ema_series(weeks, period) if len(weeks) >= 3 * period else []
        out[f"weekly_ema_{period}"] = measure(series[-1] if series else None, 3 * period, len(weeks))
    changes = [b - a for a, b in zip(closes, closes[1:])]
    gains, losses = [max(0, c) for c in changes], [max(0, -c) for c in changes]
    def wilder(values):
        if len(values) < 14:
            return None
        result = sum(values[:14]) / 14
        for value in values[14:]:
            result = (13 * result + value) / 14
        return result
    gain, loss = wilder(gains), wilder(losses)
    rsi = None if gain is None else (50 if gain == loss == 0 else 100 if loss == 0 else 100 - 100 / (1 + gain / loss))
    ranges = [max(b["h"] - b["l"], abs(b["h"] - a["c"]), abs(b["l"] - a["c"])) for a, b in zip(daily, daily[1:])]
    out["rsi_14"], out["atr_14"] = measure(rsi, 15, len(daily)), measure(wilder(ranges), 15, len(daily))
    volume = sum(b["v"] for b in intraday)
    vwap = sum((b["h"] + b["l"] + b["c"]) / 3 * b["v"] for b in intraday) / volume if volume else None
    out["session_vwap"] = measure(vwap, 1, len(intraday))
    return out


def compare(stock, benchmark):
    left, right = {b["date"]: b for b in stock}, {b["date"]: b for b in benchmark}
    common = sorted(left.keys() & right.keys())
    if not common:
        return {"status": "unavailable", "reason": "No aligned completed sessions", "periods": {}, "rs_line": []}
    last = datetime.fromisoformat(common[-1]).date()
    periods = {}
    for months, name in ((1, "1M"), (3, "3M"), (6, "6M"), (12, "1Y")):
        index = last.year * 12 + last.month - 1 - months
        year, month = index // 12, index % 12 + 1
        target = last.replace(year=year, month=month, day=min(last.day, calendar.monthrange(year, month)[1])).isoformat()
        starts = [d for d in common if d <= target]
        if not starts:
            periods[name] = {"status": "unavailable", "reason": "Insufficient aligned history"}
            continue
        first = starts[-1]
        a, b = (left[common[-1]]["c"] / left[first]["c"] - 1) * 100, (right[common[-1]]["c"] / right[first]["c"] - 1) * 100
        difference = a - b
        periods[name] = {"status": "available", "from": first, "to": common[-1], "stock_return": a,
                         "benchmark_return": b, "point_difference": difference,
                         "verdict": "in_line" if abs(difference) < 2 else "leading" if difference > 0 else "lagging"}
        periods[name]["returns"] = [{"date": d, "stock": (left[d]["c"] / left[first]["c"] - 1) * 100,
                                      "benchmark": (right[d]["c"] / right[first]["c"] - 1) * 100}
                                     for d in common if d >= first]
    ratios = [left[d]["c"] / right[d]["c"] for d in common]
    line = [{"date": d, "ratio": ratio, "sma_50": sum(ratios[i-49:i+1]) / 50 if i >= 49 else None}
            for i, (d, ratio) in enumerate(zip(common, ratios))]
    enough = len(common) >= 252
    rs_high = ratios[-1] >= max(ratios[-252:]) if enough else None
    price_high = left[common[-1]]["c"] >= max(left[d]["c"] for d in common[-252:]) if enough else None
    return {"status": "available", "periods": periods, "rs_line": line, "high_window_sessions": 252,
            "rs_high": rs_high, "price_high": price_high,
            "flag": "rs_leads_price" if rs_high and price_high is False else "aligned_highs" if rs_high and price_high else "none" if enough else "unavailable",
            "description": "Historical comparison, not a prediction"}


def playbook_evidence(daily, weekly, indicators, *, posture, rating=None, ath_verified=False, params=None, intraday=(), spread=None, catalyst=None):
    params = params or DEFAULT_PLAYBOOKS
    price = daily[-1]["c"] if daily else None
    prior = daily[-2] if len(daily) > 1 else None
    def value(name):
        return indicators[name]["value"]
    def rule(name, measured, expected, result):
        return {"rule": name, "value": measured, "required": expected, "pass": result,
                "coverage": "known" if result is not None else "unavailable"}
    def test(name, measured, expected, fn):
        return rule(name, measured, expected, fn(measured) if measured is not None else None)
    sma50, sma200, w8, w9 = (value(k) for k in ("sma_50", "sma_200", "weekly_ema_8", "weekly_ema_9"))
    above50 = rule("above_sma_50", price, sma50, price > sma50 if price and sma50 else None)
    out = []
    for key, p in params.items():
        postures = p.get("postures", ["healthy"] if key == "bo" else ["healthy", "selective"])
        rules = [rule("market_posture", posture, postures, posture in postures if posture else None)]
        if key == "lpb":
            zone = (0 if min(w8, w9) <= price <= max(w8, w9) else min(abs(price / w - 1) * 100 for w in (w8, w9))) if price and w8 and w9 else None
            rules += [test("published_rs", rating, p["rs"], lambda x: x >= p["rs"]), above50,
                      rule("above_sma_200", price, sma200, price > sma200 if price and sma200 else None),
                      rule("sma_50_above_200", sma50, sma200, sma50 > sma200 if sma50 and sma200 else None),
                      test("weekly_ema_zone_percent", zone, p["zone"], lambda x: x <= p["zone"]),
                      rule("close_above_prior_high", price, prior["h"] if prior else None, price > prior["h"] if price and prior else None)]
        elif key == "bo":
            base = daily[-p["base"]-1:-1] if len(daily) > p["base"] else []
            high, low = (max(b["h"] for b in base), min(b["l"] for b in base)) if base else (None, None)
            volume_avg = sum(b["v"] for b in daily[-p["volume_days"]-1:-1]) / p["volume_days"] if len(daily) > p["volume_days"] else None
            volume_ratio = daily[-1]["v"] / volume_avg if volume_avg else None
            rules += [above50, rule("base_days", len(base), p["base"], len(base) == p["base"]),
                      test("base_range_percent", (high - low) / high * 100 if high else None, p["maxStop"], lambda x: x <= p["maxStop"]),
                      rule("close_above_base_high", price, high, price > high if price and high else None),
                      test("break_volume_ratio", volume_ratio, p["vol"], lambda x: x >= p["vol"]),
                      test("stop_distance_percent", (price - low) / price * 100 if price and low else None, p["maxStop"], lambda x: 0 < x <= p["maxStop"])]
        elif key == "bor":
            base_days = params["bo"]["base"]
            breakout = None
            for i in range(max(base_days, len(daily) - p["days"] - 1), len(daily) - 1):
                base = daily[i-base_days:i]
                high, low = max(b["h"] for b in base), min(b["l"] for b in base)
                if daily[i]["c"] > high and (high - low) / high * 100 <= params["bo"]["maxStop"]:
                    breakout = (i, high)
            level = breakout[1] if breakout else None
            rules += [above50, rule("verified_recent_breakout", len(daily)-1-breakout[0] if breakout else None, p["days"], bool(breakout) if len(daily) >= base_days + p["days"] else None),
                      test("retest_distance_percent", abs(price / level - 1) * 100 if level and price else None, p["near"], lambda x: x <= p["near"]),
                      rule("daily_close_holds_level", price, level, price >= level if price and level else None)]
        elif key == "ath":
            breakout = None
            if ath_verified and len(daily) > 1:
                cutoff = datetime.fromisoformat(daily[-1]["date"]) - timedelta(weeks=p["weeks"])
                previous_high = daily[0]["h"]
                for i in range(1, len(daily) - 1):
                    if daily[i]["h"] > previous_high and datetime.fromisoformat(daily[i]["date"]) >= cutoff:
                        breakout = (i, previous_high)
                    previous_high = max(previous_high, daily[i]["h"])
            level = breakout[1] if breakout else None
            rules += [test("published_rs", rating, 80, lambda x: x >= 80),
                      rule("verified_ath_history", ath_verified, True, ath_verified),
                      rule("new_high_within_weeks", daily[breakout[0]]["date"] if breakout else None, p["weeks"], bool(breakout) if ath_verified else None),
                      test("retest_distance_percent", abs(price / level - 1) * 100 if level and price else None, p["near"], lambda x: x <= p["near"]),
                      rule("daily_close_holds_old_ath", price, level, price > level if price and level else None)]
        else:
            from services.catalyst_service import evaluate_orb_catalyst
            opening = [b for b in intraday if 570 <= datetime.fromtimestamp(b["t"]/1000, timezone.utc).astimezone(ET).hour * 60 + datetime.fromtimestamp(b["t"]/1000, timezone.utc).astimezone(ET).minute < 570 + p["minutes"]]
            range_ready = len(opening) == p["minutes"] // 5
            opening_high = max((b["h"] for b in opening), default=None) if range_ready else None
            current = intraday[-1]["c"] if intraday else None
            vwap = value("session_vwap")
            gap_pct = ((opening[0]["o"] - price) / price * 100.0) if (opening and price) else None
            orb_pass, orb_detail = evaluate_orb_catalyst(catalyst, gap_pct=gap_pct)
            rules += [rule("news_or_earnings_gap", orb_detail if orb_pass is not None else None, True, orb_pass),
                      rule("opening_high_set", opening_high, p["minutes"], True if range_ready else None),
                      rule("close_above_opening_high", current, opening_high, current > opening_high if current and opening_high else None),
                      rule("above_session_vwap", current, vwap, current > vwap if current and vwap else None),
                      test("spread_cents", spread * 100 if spread is not None else None, p["spread"], lambda x: 0 <= x <= p["spread"])]
        from domain.setup_proximity import enrich_playbook_proximity
        result = False if any(r["pass"] is False for r in rules) else None if any(r["pass"] is None for r in rules) else True
        out.append(enrich_playbook_proximity({"id": key, "parameters": p, "match": result, "rules": rules}))
    return out


def assemble_analysis(
    conid: int,
    daily: list[dict],
    weekly: list[dict],
    intraday: list[dict],
    *,
    ath_status: str = "unknown",
    posture: str | None = None,
    rating: float | None = None,
    params: dict | None = None,
    spread: float | None = None,
    catalyst=None,
) -> dict:
    indicators = indicator_evidence(daily, weekly, intraday)
    return {
        "conid": conid,
        "source": "tws",
        "completed_bars_only": True,
        "indicators": indicators,
        "coverage": {
            "daily": len(daily),
            "weekly": len(weekly),
            "rs": "top_30_only",
            "ath": ath_status,
        },
        "playbooks": playbook_evidence(
            daily,
            weekly,
            indicators,
            posture=posture,
            rating=rating,
            ath_verified=ath_status == "verified",
            params=params,
            intraday=intraday,
            spread=spread,
            catalyst=catalyst,
        ),
    }
