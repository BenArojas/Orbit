from datetime import datetime, timedelta
from decimal import Decimal
import math

from domain.option_pricing import black_scholes_price, ceil_option_tick
from models.option_comparison import OptionCandidate, OptionThesis, PayoffPoint, RankedContract
from services.market_data_quality import QUOTE_MAX_AGE_SECONDS
from services.plan_values import ET

OPENING_ALLOWANCE = 0.04
EXIT_ALLOWANCE = 0.04
STRESS_DAYS = 7
STRESS_IV = 0.04


def _structure_value(candidate, spot, at, volatility_shift=0.0):
    remaining = (candidate.expires_at - at).total_seconds() / 86400
    if remaining <= 0:
        return None
    long = candidate.long
    if long.iv <= volatility_shift:
        return None
    value = black_scholes_price(spot, long.strike, remaining, long.iv - volatility_shift, long.right)
    short = candidate.short
    if short is None:
        return value
    if short.iv <= volatility_shift:
        return None
    cover = black_scholes_price(spot, short.strike, remaining, short.iv - volatility_shift, short.right)
    return max(0.0, min(abs(long.strike - short.strike), value - cover))


def _valid_structure(candidate, thesis):
    long, short = candidate.long, candidate.short
    right = "C" if thesis.direction == "up" else "P"
    if long.right != right or candidate.priced_at >= thesis.expected_move_at:
        return False
    try:
        expiry = datetime.strptime(long.expiry, "%Y%m%d").date()
    except ValueError:
        return False
    dte = (expiry - candidate.priced_at.astimezone(ET).date()).days
    if not thesis.min_dte <= dte <= thesis.max_dte or thesis.expected_move_at >= candidate.expires_at:
        return False
    if short and (short.conid == long.conid or short.expiry != long.expiry or short.right != right
                  or short.trading_class != long.trading_class
                  or (short.strike <= long.strike if right == "C" else short.strike >= long.strike)):
        return False
    return all(
        math.isfinite(leg.iv) and 0 < leg.iv <= 5 and 0 < leg.bid <= leg.ask
        and math.isfinite(leg.ask) and math.isfinite(leg.tick) and leg.tick > 0
        and 0 <= (candidate.priced_at - leg.quoted_at).total_seconds() <= QUOTE_MAX_AGE_SECONDS
        for leg in (long, short) if leg is not None
    )


def _pnl(candidate, spot, at, debit, volatility_shift=0.0):
    value = _structure_value(candidate, spot, at, volatility_shift)
    return None if value is None else round((max(0, value - EXIT_ALLOWANCE) - debit) * candidate.multiplier, 2)


def _ratio(target, invalidation, cost):
    if target is None or invalidation is None or target <= 0 or invalidation >= -max(1.0, cost * 0.01):
        return None
    return round(target / -invalidation, 4)


def _payoff(candidate, thesis, debit):
    levels = [float(thesis.invalidation), float(thesis.trigger), float(thesis.target)]
    low, high = min(levels), max(levels)
    step = (high - low) / 6
    samples = sorted(set(levels + [round(low + step * index, 4) for index in range(-1, 8) if low + step * index > 0]))
    return [PayoffPoint(spot=spot, pnl=_pnl(candidate, spot, thesis.expected_move_at, debit)) for spot in samples]


def _price_candidate(candidate, thesis):
    if not _valid_structure(candidate, thesis):
        return None
    long, short = candidate.long, candidate.short
    quoted = float(Decimal(str(long.ask)) - (Decimal(str(short.bid)) if short else Decimal(0)))
    trigger_value = _structure_value(candidate, float(thesis.trigger), candidate.priced_at)
    if quoted <= 0 or trigger_value is None:
        return None
    tick = 0.01 if short else long.tick
    debit = ceil_option_tick(max(quoted, trigger_value + OPENING_ALLOWANCE), tick)
    cost = round(debit * candidate.multiplier, 2)
    if cost > thesis.max_debit or (short and debit >= abs(long.strike - short.strike)):
        return None
    target = _pnl(candidate, float(thesis.target), thesis.expected_move_at, debit)
    invalidation = _pnl(candidate, float(thesis.invalidation), thesis.expected_move_at, debit)
    ratio = _ratio(target, invalidation, cost)
    if ratio is None:
        return None
    late = thesis.expected_move_at + timedelta(days=STRESS_DAYS)
    stressed_target = _pnl(candidate, float(thesis.target), late, debit, STRESS_IV)
    stressed_invalidation = _pnl(candidate, float(thesis.invalidation), late, debit, STRESS_IV)
    return RankedContract(
        candidate=candidate, debit=debit, quoted_debit=round(quoted, 4), cost=cost, target_pnl=target,
        invalidation_pnl=invalidation, reward_risk=ratio, stressed_target_pnl=stressed_target,
        stressed_invalidation_pnl=stressed_invalidation, stressed_ratio=_ratio(stressed_target, stressed_invalidation, cost),
        payoff=_payoff(candidate, thesis, debit),
    )


def rank_contracts(candidates: list[OptionCandidate], thesis: OptionThesis) -> list[RankedContract]:
    ranked = [item for candidate in candidates if (item := _price_candidate(candidate, thesis)) is not None]
    ranked.sort(key=lambda row: (-row.reward_risk, row.cost, row.candidate.long.conid,
                                 row.candidate.short.conid if row.candidate.short else 0))
    stressed = sorted((row for row in ranked if row.stressed_ratio is not None),
                      key=lambda row: (-row.stressed_ratio, row.cost, row.candidate.long.conid,
                                       row.candidate.short.conid if row.candidate.short else 0))
    for index, row in enumerate(stressed, 1):
        row.stressed_rank = index
    for index, row in enumerate(ranked, 1):
        row.rank = index
    return ranked
