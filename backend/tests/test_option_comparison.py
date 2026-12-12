from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from deps import require_product_data
from domain.option_comparison import rank_contracts
from domain.option_pricing import black_scholes_price
from models.option_comparison import ComparisonLeg, OptionCandidate, OptionComparisonRequest, OptionSelection, OptionThesis
from routers import options as routes
from services.option_comparison import OptionComparisonService, _expiry_cutoff

NOW = datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)


def thesis(**overrides):
    return OptionThesis(**{
        "symbol": "demo", "direction": "up", "trigger": "100", "target": "105", "invalidation": "98",
        "max_debit": "400", "expected_move_at": NOW + timedelta(days=10), "min_dte": 45, "max_dte": 60,
        **overrides,
    })


class ComparisonData:
    def __init__(self, expiries=None):
        self.expiries = expiries or ["20261218", "20270122", "20270129", "20270201", "20270205", "20270301"]
        self.lookups = []
        self.contracts = {}
        self.stale = False
        self.delayed = False
        self.duplicate = False
        self.moved = False

    async def get_conid(self, symbol):
        assert symbol == "DEMO"
        return 88

    async def contract_info(self, conid):
        return {"conid": conid, "symbol": "DEMO", "secType": "STK", "currency": "USD"}

    async def option_expirations(self, symbol, conid):
        return self.expiries

    async def option_strikes(self, conid, expiry):
        return {"call": list(range(85, 120)), "put": list(range(85, 120))}

    async def option_contract_info(self, underlying, expiry, strike, right):
        self.lookups.append((expiry, strike, right))
        conid = int(expiry) * 1000 + int(strike)
        result = {"conid": conid, "symbol": "DEMO", "secType": "OPT", "multiplier": "100", "currency": "USD",
                  "strike": strike, "right": right, "expiry": expiry, "min_tick": 0.01, "trading_class": "DEMO"}
        self.contracts[conid] = result
        return [result, {**result, "conid": conid + 1}] if self.duplicate else [result]

    async def snapshot(self, conids):
        quote_time = NOW - timedelta(seconds=6 if self.stale else 0)
        metadata = {"received_at": quote_time.isoformat(), "market_data_type": "delayed" if self.delayed else "live"}
        rows = [{"conid": 88, "secType": "STK", "31": 100, **metadata}]
        for conid in conids:
            if conid == 88:
                continue
            leg = self.contracts[conid]
            dte = (_expiry_cutoff(leg["expiry"], "STK", "DEMO") - NOW).total_seconds() / 86400
            mid = black_scholes_price(100, leg["strike"], dte, 0.20, leg["right"])
            mid += 8 if self.moved else 0
            rows.append({"conid": conid, "secType": "OPT", "84": round(max(mid - 0.02, 0.01), 2),
                         "86": round(max(mid + 0.02, 0.03), 2), "7762": 100, "greeks": {"impliedVol": 0.20}, **metadata})
        return rows


@pytest.mark.parametrize("direction", ["up", "down"])
async def test_comparison_is_bounded_and_ranks_longs_and_verticals_on_same_levels(direction):
    data = ComparisonData()
    settings = thesis(direction=direction, target=105 if direction == "up" else 95,
                      invalidation=98 if direction == "up" else 102)
    result = await OptionComparisonService(data, now_fn=lambda: NOW).compare_options(OptionComparisonRequest(thesis=settings))
    assert result.underlying_price == 100
    assert set(result.coverage.checked_expiries) <= {"20270122", "20270129", "20270201", "20270205"}
    assert len(data.lookups) <= 15 and len(result.coverage.checked_expiries) == 3
    assert sorted(set(right for _, _, right in data.lookups)) == (["C"] if direction == "up" else ["P"])
    assert {row.candidate.short is None for row in result.contracts} == {True, False}
    assert result.contracts[0].rank == 1 and result.draft is None
    assert all(row.cost <= 400 and row.target_pnl > 0 > row.invalidation_pnl and row.payoff for row in result.contracts)
    assert any(row.stressed_ratio is not None and row.stressed_ratio != row.reward_risk for row in result.contracts)


@pytest.mark.parametrize("problem", ["duplicate", "stale", "delayed"])
async def test_unusable_market_or_contract_identity_cannot_rank_or_stage(problem):
    data = ComparisonData()
    setattr(data, problem, True)
    result = await OptionComparisonService(data, now_fn=lambda: NOW).compare_options(OptionComparisonRequest(thesis=thesis()))
    assert not result.contracts and result.reason and result.draft is None


async def test_expired_thesis_and_unlisted_window_never_substitute_expiries():
    data = ComparisonData()
    service = OptionComparisonService(data, now_fn=lambda: NOW)
    for inputs in [thesis(expected_move_at=NOW), thesis(min_dte=10, max_dte=10)]:
        result = await service.compare_options(OptionComparisonRequest(thesis=inputs))
        assert not result.contracts and result.reason
    assert not data.lookups


async def test_recheck_only_exact_legs_and_withholds_draft_after_reprice():
    data = ComparisonData()
    service = OptionComparisonService(data, now_fn=lambda: NOW)
    inputs = thesis()
    result = await service.compare_options(OptionComparisonRequest(thesis=inputs))
    long = next(row for row in result.contracts if not row.candidate.short)
    selection = long.candidate.selection
    request = OptionComparisonRequest(thesis=inputs, selection=selection)
    data.lookups.clear()
    checked = await service.compare_options(request)
    assert len(data.lookups) == 1 and checked.draft is not None
    assert checked.draft.option_anchor.trigger_price == inputs.trigger
    assert checked.draft.option_anchor.stop_price == inputs.invalidation
    assert checked.draft.conid == selection.long_conid and checked.draft.entry_expires_at is None
    wrong = request.model_copy(update={"selection": selection.model_copy(update={"long_conid": selection.long_conid + 999})})
    assert (await service.compare_options(wrong)).draft is None
    data.moved = True
    assert (await service.compare_options(request)).draft is None


async def test_leaps_expiry_outside_default_calendar_has_verified_cutoff():
    inputs = thesis(min_dte=365, max_dte=730, max_debit=2000)
    data = ComparisonData(expiries=["20280303", "20280602", "20281124"])
    result = await OptionComparisonService(data, now_fn=lambda: NOW).compare_options(OptionComparisonRequest(thesis=inputs))
    assert result.contracts and result.coverage.considered_structures > 0
    assert _expiry_cutoff("20281124", "STK", "DEMO").hour == 18  # 1 p.m. ET on the NYSE early close


def test_public_rank_uses_explicit_cutoff_and_dte_and_does_not_retime_stress():
    option = ComparisonLeg(conid=800, expiry="20261207", strike=100, right="C", bid=0.40, ask=0.50,
                           trading_class="DEMO", tick=0.01, iv=0.25, quoted_at=NOW)
    selection = OptionSelection(expiry=option.expiry, long_conid=option.conid, long_strike=100)
    cutoff = _expiry_cutoff(option.expiry, "STK", "DEMO")
    candidate = OptionCandidate(long=option, selection=selection, expires_at=cutoff, priced_at=NOW)
    fast = thesis(min_dte=0, max_dte=0, expected_move_at=NOW + timedelta(hours=1))
    ranked = rank_contracts([candidate], fast)
    assert ranked and ranked[0].stressed_ratio is ranked[0].stressed_target_pnl is None
    assert not rank_contracts([candidate], fast.model_copy(update={"expected_move_at": cutoff}))
    assert not rank_contracts([candidate], fast.model_copy(update={"min_dte": 1, "max_dte": 1}))


def test_http_compare_returns_model_and_requires_complete_thesis(monkeypatch):
    data = ComparisonData()
    monkeypatch.setattr(routes, "OptionComparisonService", lambda data: OptionComparisonService(data, now_fn=lambda: NOW))
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[require_product_data] = lambda: data
    with TestClient(app) as client:
        body = {"thesis": thesis().model_dump(mode="json")}
        result = client.post("/data/options/copilot/compare", json=body)
        assert result.status_code == 200 and result.json()["contracts"]
        del body["thesis"]["target"]
        assert client.post("/data/options/copilot/compare", json=body).status_code == 422
