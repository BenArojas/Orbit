"""Options Copilot service: chart levels, parallel mini-chain, and 3 plain-English choices."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone

from domain.option_pricing import classify_liquidity, expected_move
from domain.options_copilot import build_copilot_choices, select_expiration
from models.options_copilot import (
    MiniChainLeg,
    MiniChainStrike,
    MiniOptionChainResponse,
    OptionIntentRequest,
    OptionIntentResponse,
    ProGreeksDetails,
)
from services.options import OptionLookupError, OptionService
from services.plan_analysis import completed_bars, indicator_evidence
from services.tws_data import TwsDataService


def _dte_for(expiration: str, today: date) -> int:
    if len(expiration) == 8 and expiration.isdigit():
        exp = date(int(expiration[:4]), int(expiration[4:6]), int(expiration[6:8]))
        return max(0, (exp - today).days)
    return 0


def _to_mini_leg(contract, dte: int) -> MiniChainLeg:
    bid, ask, last = contract.bid, contract.ask, contract.last_price
    mid = round((bid + ask) / 2.0, 4) if (bid is not None and ask is not None and bid >= 0 and ask > 0) else last
    spread = round(ask - bid, 4) if (bid is not None and ask is not None and ask >= bid) else None
    spread_pct = round(spread / mid, 4) if (spread is not None and mid and mid > 0) else None
    liq_status, liq_warn = classify_liquidity(bid, ask, contract.volume)
    greeks = contract.greeks or {}
    return MiniChainLeg(
        conid=contract.contract_id,
        right=contract.right,
        bid=bid,
        ask=ask,
        mid=mid,
        last=last,
        spread=spread,
        spread_pct=spread_pct,
        volume=contract.volume,
        liquidity_status=liq_status,
        liquidity_warning=liq_warn,
        pro_details=ProGreeksDetails(
            delta=greeks.get("delta", contract.delta),
            gamma=greeks.get("gamma"),
            theta=greeks.get("theta"),
            vega=greeks.get("vega"),
            iv=greeks.get("impliedVol"),
            dte=dte,
        ),
    )


def _select_strikes_around_atm(all_strikes: list[float], spot: float | None, count: int) -> tuple[list[float], float | None]:
    if not all_strikes:
        return [], None
    if spot is None or spot <= 0:
        mid_idx = len(all_strikes) // 2
    else:
        mid_idx = min(range(len(all_strikes)), key=lambda i: abs(all_strikes[i] - spot))
    lo = max(0, mid_idx - count)
    hi = min(len(all_strikes), mid_idx + count + 1)
    return all_strikes[lo:hi], all_strikes[mid_idx]


def _extract_chart_levels(daily_bars: list[dict], indicators: dict) -> dict[str, float | None]:
    pdh = daily_bars[-1]["h"] if daily_bars else None
    pdl = daily_bars[-1]["l"] if daily_bars else None
    recent = daily_bars[-20:] if daily_bars else []
    support = min((b["l"] for b in recent), default=None)
    resistance = max((b["h"] for b in recent), default=None)
    return {
        "pdh": pdh,
        "pdl": pdl,
        "ema_9": (indicators.get("ema_9") or {}).get("value"),
        "ema_21": (indicators.get("ema_21") or {}).get("value"),
        "ema_50": (indicators.get("ema_50") or {}).get("value"),
        "atr_14": (indicators.get("atr_14") or {}).get("value"),
        "support": support,
        "resistance": resistance,
    }


class OptionsCopilotService:
    """Orchestrates mini-chain loading, chart-level inspection, and guided proposals."""

    def __init__(self, ibkr: TwsDataService, *, today_fn=None) -> None:
        self.ibkr = ibkr
        self.options = OptionService(ibkr)
        self._today = today_fn or (lambda: datetime.now(timezone.utc).date())

    async def mini_chain(
        self,
        underlying_conid: int,
        expiration: str,
        *,
        strikes_around_atm: int = 5,
    ) -> MiniOptionChainResponse:
        meta, all_strikes = await asyncio.gather(
            self.ibkr.contract_info(underlying_conid),
            self.options.strikes(underlying_conid, expiration),
        )
        spot = await self._spot_price(underlying_conid)
        chosen, atm_strike = _select_strikes_around_atm(all_strikes, spot, strikes_around_atm)
        dte = _dte_for(expiration, self._today())
        pairs = await asyncio.gather(
            *(self.options.contract_pair(underlying_conid, expiration, s) for s in chosen),
            return_exceptions=True,
        )
        rows: list[MiniChainStrike] = []
        atm_iv: float | None = None
        for strike, pair in zip(chosen, pairs):
            if isinstance(pair, BaseException):
                continue
            call_leg = _to_mini_leg(pair["call"], dte) if "call" in pair else None
            put_leg = _to_mini_leg(pair["put"], dte) if "put" in pair else None
            if call_leg is None and put_leg is None:
                continue
            if strike == atm_strike:
                atm_iv = (call_leg.pro_details.iv if call_leg else None) or (put_leg.pro_details.iv if put_leg else None)
            rows.append(MiniChainStrike(strike=strike, is_atm=(strike == atm_strike), call=call_leg, put=put_leg))
        return MiniOptionChainResponse(
            underlying_conid=underlying_conid,
            underlying_symbol=str(meta.get("symbol") or ""),
            spot_price=spot,
            expiration=expiration,
            dte=dte,
            expected_move=expected_move(spot, max(dte, 1), iv=atm_iv),
            strikes=rows,
        )

    async def propose(self, request: OptionIntentRequest) -> OptionIntentResponse:
        symbol = request.symbol.strip().upper()
        conid = await self.ibkr.get_conid(symbol)
        meta, expirations, chart_levels, spot = await asyncio.gather(
            self.ibkr.contract_info(conid),
            self.options.expirations(conid, symbol),
            self._chart_levels(conid),
            self._spot_price(conid),
        )
        picked = select_expiration(expirations, request.timeframe, self._today())
        if picked is None:
            raise OptionLookupError(f"No suitable option expirations found for {symbol}")
        expiration, dte = picked
        chain = await self.mini_chain(conid, expiration, strikes_around_atm=5)
        effective_spot = spot or chain.spot_price or chart_levels.get("pdh") or 0.0
        choices, hint = build_copilot_choices(
            request=request,
            underlying_conid=conid,
            symbol=symbol,
            spot=effective_spot,
            expiration=expiration,
            dte=dte,
            strikes=chain.strikes,
            chart_levels=chart_levels,
        )
        sec_type = "IND" if str(meta.get("secType") or "").upper() == "IND" else "STK"
        exp_move = chain.expected_move or expected_move(effective_spot, max(dte, 1), atr_14=chart_levels.get("atr_14"))
        return OptionIntentResponse(
            underlying_conid=conid,
            underlying_symbol=symbol,
            underlying_sec_type=sec_type,
            spot_price=effective_spot or None,
            expiration=expiration,
            dte=dte,
            chart_levels=chart_levels,
            expected_move=exp_move,
            smaller_underlying_hint=hint,
            choices=choices,
        )

    async def _spot_price(self, conid: int) -> float | None:
        try:
            rows = await self.ibkr.snapshot(conids=[conid])
        except Exception:
            return None
        if not rows:
            return None
        row = rows[0]
        for key in ("31", "7741", "84", "86"):
            val = row.get(key)
            if isinstance(val, (int, float)) and val > 0:
                return float(val)
        return None

    async def _chart_levels(self, conid: int) -> dict[str, float | None]:
        try:
            raw = await self.ibkr.history_bars(conid, period="3m", bar="1d")
            now = datetime.now(timezone.utc)
            daily = completed_bars(raw, now)
            ind = indicator_evidence(daily, [])
            return _extract_chart_levels(daily, ind)
        except Exception:
            return {}
