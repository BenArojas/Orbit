import asyncio
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
import math
from typing import Literal


from domain.option_comparison import EXIT_ALLOWANCE, OPENING_ALLOWANCE, STRESS_DAYS, STRESS_IV, rank_contracts
from domain.option_pricing import DEFAULT_RISK_FREE_RATE, classify_liquidity
from exceptions import IBKRError
from models.option_comparison import (
    ComparisonLeg, OptionCandidate, OptionComparisonCoverage, OptionComparisonRequest, OptionComparisonResult,
    OptionSelection,
)
from models.plan_engine import PlanDraft
from services.market_data_quality import QUOTE_MAX_AGE_SECONDS
from services.option_repricing import fresh_comparison_quote
from services.options import OptionLookupError, OptionService
from services.plan_values import ET
from services.session_clock_cache import cached_session_bounds

MAX_EXPIRIES = 3
STRIKES_PER_EXPIRY = 5
MAX_RESULTS = 8
_ASSUMPTIONS = [
    f"European Black–Scholes at a {DEFAULT_RISK_FREE_RATE:.1%} model rate using each leg's current IBKR implied volatility.",
    f"Opening debit uses the higher of the live executable quote and modeled debit at the trigger plus USD {OPENING_ALLOWANCE:.2f}. "
    f"Modeled exit deducts USD {EXIT_ALLOWANCE:.2f} per unit. Commission, dividends and early exercise are excluded.",
    f"Stress test moves the same levels {STRESS_DAYS} days later with each leg's IV down {STRESS_IV:.0%} points. "
    "No stress ratio is shown when expiry or invalidation makes the comparison unusable.",
    "Minimum modeled loss is the greater of USD 1 and 1% of debit. Wide spreads, thin volume when reported and stale quotes are excluded.",
    "Regular-session close models expiry. Index series with uncertain intraday cutoff use the prior regular session close.",
]


def _expiry_date(expiry):
    try:
        return datetime.strptime(expiry, "%Y%m%d").date()
    except (ValueError, TypeError):
        return None


def _eligible_expiries(expiries, thesis, now):
    today = now.astimezone(ET).date()
    move_day = thesis.expected_move_at.astimezone(ET).date()
    return sorted({expiry for expiry in expiries if (day := _expiry_date(expiry)) and day >= move_day
                   and thesis.min_dte <= (day - today).days <= thesis.max_dte})


def _selected_expiries(eligible):
    if len(eligible) <= MAX_EXPIRIES:
        return eligible
    return [eligible[0], eligible[len(eligible) // 2], eligible[-1]]


@lru_cache(maxsize=6)
def _extended_calendar(year):
    import exchange_calendars as xcals

    return xcals.get_calendar("XNYS", start=f"{year - 1}-12-01", end=f"{year + 1}-01-31")


def _session_close(day):
    noon = datetime.combine(day, time(12), tzinfo=ET)
    try:
        bounds = cached_session_bounds(noon)
    except ValueError:
        calendar = _extended_calendar(day.year)
        return calendar.session_close(day).to_pydatetime() if calendar.is_session(day) else None
    return bounds[1] if bounds else None


def _expiry_cutoff(expiry, sec_type, trading_class):
    expiry_day = _expiry_date(expiry)
    if expiry_day is None:
        return None
    back = 1 if sec_type == "IND" and trading_class != "SPXW" else 0
    for offset in range(back, back + 4):
        if close := _session_close(expiry_day - timedelta(days=offset)):
            return close
    return None


def _sample_strikes(strikes, thesis):
    values = sorted({strike for strike in strikes if math.isfinite(strike) and strike > 0})
    if len(values) <= STRIKES_PER_EXPIRY:
        return values
    sampled = []
    trigger, target = float(thesis.trigger), float(thesis.target)
    for anchor in (trigger, target, (trigger + target) / 2):
        strike = min(values, key=lambda value: abs(value - anchor))
        if strike not in sampled:
            sampled.append(strike)
    sampled += [strike for strike in sorted(values, key=lambda value: abs(value - trigger)) if strike not in sampled]
    return sorted(sampled[:STRIKES_PER_EXPIRY])


def _exact_contract(rows, expiry, strike, right, symbol):
    matches = [row for row in rows if row.get("secType") == "OPT" and row.get("currency") == "USD"
               and str(row.get("multiplier")) == "100" and row.get("symbol") == symbol
               and row.get("right") == right and row.get("strike") == strike
               and str(row.get("expiry", ""))[:8] == expiry and isinstance(row.get("conid"), int) and row["conid"] > 0]
    return matches[0] if len(matches) == 1 else None


def _underlying_display(row, now):
    timestamp = fresh_comparison_quote(row, now)
    if not timestamp:
        return None, None
    last, bid, ask = row.get("31"), row.get("84"), row.get("86")
    if isinstance(last, (int, float)) and math.isfinite(last) and last > 0:
        return last, timestamp
    if all(isinstance(value, (int, float)) and math.isfinite(value) for value in (bid, ask)) and 0 < bid <= ask:
        return (bid + ask) / 2, timestamp
    return None, None


def _comparison_leg(contract, snapshot, now):
    quoted_at = fresh_comparison_quote(snapshot, now)
    if not quoted_at or snapshot.get("secType") != "OPT":
        return None
    bid, ask, volume = snapshot.get("84"), snapshot.get("86"), snapshot.get("7762")
    iv = (snapshot.get("greeks") or {}).get("impliedVol")
    tick = contract.get("min_tick")
    if not all(isinstance(value, (int, float)) and math.isfinite(value) and value > 0 for value in (bid, ask, iv, tick)):
        return None
    liquidity, _ = classify_liquidity(bid, ask, volume)
    if liquidity != "liquid":
        return None
    return ComparisonLeg(conid=contract["conid"], strike=contract["strike"], right=contract["right"],
                         expiry=contract["expiry"][:8], trading_class=contract.get("trading_class"),
                         bid=bid, ask=ask, iv=iv, tick=tick, quoted_at=quoted_at)


def _selection(long, short=None):
    return OptionSelection(expiry=str(long["expiry"])[:8], long_conid=long["conid"], long_strike=str(long["strike"]),
                           short_conid=short["conid"] if short else None, short_strike=str(short["strike"]) if short else None)


def _as_candidate(long, short, sec_type, now):
    cut = _expiry_cutoff(long.expiry, sec_type, long.trading_class)
    if cut is None:
        return None
    selection = _selection(long.model_dump(), short.model_dump() if short else None)
    return OptionCandidate(long=long, short=short, expires_at=cut, priced_at=now, selection=selection)


def _candidates(legs, sec_type, now, selected):
    if selected:
        by_id = {leg.conid: leg for leg in legs}
        long = by_id.get(selected.long_conid)
        short = by_id.get(selected.short_conid)
        if not long or (selected.short_conid is not None and not short):
            return []
        item = _as_candidate(long, short, sec_type, now)
        return [item] if item and item.selection == selected else []
    groups = {}
    for leg in legs:
        groups.setdefault((leg.expiry, leg.trading_class), []).append(leg)
    candidates = []
    for group in groups.values():
        ordered = sorted(group, key=lambda leg: leg.strike, reverse=group[0].right == "P")
        for idx, long in enumerate(ordered):
            for short in [None, *ordered[idx + 1:idx + 3]]:
                if candidate := _as_candidate(long, short, sec_type, now):
                    candidates.append(candidate)
    return candidates


def _stage_draft(thesis, selected, conid, now):
    candidate = selected.candidate
    long, short = candidate.long, candidate.short
    anchor = {
        "underlying_symbol": thesis.symbol, "underlying_conid": conid, "direction": thesis.direction,
        "trigger_price": thesis.trigger, "target_price": thesis.target, "stop_price": thesis.invalidation,
        "trigger_condition": "above" if thesis.direction == "up" else "below",
    }
    spread = {
        "spread_type": "bull_call" if long.right == "C" else "bear_put", "long_conid": long.conid,
        "short_conid": short.conid, "long_strike": long.strike, "short_strike": short.strike,
        "expiry": long.expiry, "right": long.right, "underlying_conid": conid, "underlying_symbol": thesis.symbol,
    } if short else None
    intraday = now.astimezone(ET).date() == thesis.expected_move_at.astimezone(ET).date()
    return PlanDraft(conid=long.conid, instrument="option_spread" if short else "option", entry=Decimal(str(selected.debit)),
                     risk_budget=thesis.max_debit, horizon="intraday" if intraday else "swing",
                     spread=spread, option_anchor=anchor, watching=True)


def _display_contracts(ranked):
    results = ranked[:MAX_RESULTS]
    if len(results) > 1 and len({row.candidate.short is None for row in results}) == 1:
        other = next((row for row in ranked[MAX_RESULTS:] if (row.candidate.short is None) != (
            results[0].candidate.short is None
        )), None)
        if other:
            results[-1] = other
    return results


class OptionComparisonService:
    def __init__(self, data, *, now_fn=None):
        self.data = data
        self.options = OptionService(data)
        self.now = now_fn or (lambda: datetime.now(timezone.utc))
        self._slots = asyncio.Semaphore(4)

    async def compare_options(self, request: OptionComparisonRequest) -> OptionComparisonResult:
        thesis = request.thesis
        result = OptionComparisonResult(symbol=thesis.symbol, checked_at=self.now(), assumptions=_ASSUMPTIONS)
        if thesis.expected_move_at <= result.checked_at:
            result.reason = "The expected move time has passed."
            return result
        conid = await self.data.get_conid(thesis.symbol)
        result.underlying_conid = conid
        metadata = await self.data.contract_info(conid)
        sec_type = metadata.get("secType")
        if (metadata.get("symbol") != thesis.symbol or metadata.get("conid", conid) != conid
                or sec_type not in {"STK", "IND"} or metadata.get("currency") != "USD"):
            result.reason = "The US stock or index identity could not be verified."
            return result
        try:
            expiries = await self.options.expirations(conid, thesis.symbol)
        except OptionLookupError:
            expiries = []
        eligible = _eligible_expiries(expiries, thesis, result.checked_at)
        result.coverage.eligible_expiries = eligible
        selected = request.selection
        checked = ([selected.expiry] if selected.expiry in eligible else []) if selected else _selected_expiries(eligible)
        result.coverage.checked_expiries = checked
        if not checked:
            result.reason = "No broker expiry fits the requested window and expected move time."
            return result
        contracts = await self._discover(conid, thesis, checked, selected, result.coverage)
        snapshot = await self.data.snapshot(conids=[conid, *sorted(contracts)])
        return self._price(result, request, contracts, snapshot, sec_type)

    async def _discover(self, conid, thesis, expiries, selected, coverage: OptionComparisonCoverage):
        requests = []
        if selected:
            ids = {float(selected.long_strike): selected.long_conid}
            if selected.short_strike is not None:
                ids[float(selected.short_strike)] = selected.short_conid
            requests = [(selected.expiry, strike, expected) for strike, expected in ids.items()]
        else:
            for expiry in expiries:
                try:
                    strikes = await self.options.strikes(conid, expiry)
                except IBKRError:
                    continue
                requests.extend((expiry, strike, None) for strike in _sample_strikes(strikes, thesis))
        coverage.requested_strikes = len(requests)
        right: Literal["C", "P"] = "C" if thesis.direction == "up" else "P"
        rows = await asyncio.gather(*(self._load_contract(conid, expiry, strike, right, thesis.symbol, expected)
                                      for expiry, strike, expected in requests))
        contracts = {row["conid"]: row for row in rows if row is not None}
        coverage.checked_contracts = [_selection(row) for row in contracts.values()]
        return contracts

    async def _load_contract(self, conid, expiry, strike, right, symbol, expected):
        try:
            async with self._slots:
                rows = await self.data.option_contract_info(conid, expiry, strike, right)
        except IBKRError:
            return None
        row = _exact_contract(rows, expiry, strike, right, symbol)
        if row is not None and (expected is None or row["conid"] == expected):
            return row
        return None

    def _price(self, result, request, contracts, snapshot, sec_type):
        now = self.now()
        result.checked_at = now
        by_conid = {row.get("conid"): row for row in snapshot}
        spot, spot_time = _underlying_display(by_conid.get(result.underlying_conid, {}), now)
        result.underlying_price = spot
        if not spot_time:
            result.reason = "A fresh live underlying quote is unavailable."
            return result
        legs = [leg for conid, row in contracts.items() if (leg := _comparison_leg(row, by_conid.get(conid, {}), now))]
        result.coverage.usable_legs = len(legs)
        candidates = _candidates(legs, sec_type, now, request.selection)
        ranked = rank_contracts(candidates, request.thesis)
        result.coverage.considered_structures = len(candidates)
        result.coverage.unranked_structures = len(candidates) - len(ranked)
        if not ranked:
            result.reason = "No contracts met the debit, quote, liquidity and scenario requirements."
            return result
        result.contracts = _display_contracts(ranked)
        oldest = min([spot_time, *(leg.quoted_at for row in result.contracts
                                  for leg in (row.candidate.long, row.candidate.short) if leg is not None)])
        result.valid_until = min(oldest + timedelta(seconds=QUOTE_MAX_AGE_SECONDS), request.thesis.expected_move_at)
        if request.selection:
            result.draft = _stage_draft(request.thesis, ranked[0], result.underlying_conid, now)
        return result
