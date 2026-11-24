"""Drafts are determined by market evidence and sized only by PlanEngine."""
import asyncio
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from time import monotonic
from uuid import uuid4

from exceptions import IBKRError
from models.agent_thesis import ThesisAlternative, ThesisProposal
from models.plan_engine import PlanDraft
from services.agent_thesis_context import market_summary, read_thesis_context
from services.plan_values import ET


async def propose(reads, engine, value):
    ctx = await read_thesis_context(reads, engine, value.symbol)
    if value.risk_budget > ctx["policy"].max_risk:
        raise ValueError("Risk budget exceeds your engine limit.")
    alternatives = await asyncio.gather(
        _alternative("Intraday", engine, lambda: _stock(ctx, value, "intraday")),
        _alternative("Swing", engine, lambda: _stock(ctx, value, "swing")),
        _alternative("Options", engine, lambda: _option(reads, ctx, value)),
    )
    return ThesisProposal(proposal_id=None, market=market_summary(value.symbol, ctx), alternatives=alternatives)


async def _alternative(name, engine, build):
    try:
        draft = build()
        if name == "Options":
            draft = await draft
        sized = await engine.size_draft(draft)
        if sized["sizing"]["quantity"] < (2 if draft.instrument == "stock" else 1):
            return ThesisAlternative(name=name, reason="The risk budget cannot fund this plan.")
        contract = None
        if draft.instrument == "option":
            contract = f"{sized['symbol']} {sized['expiry']} ${sized['strike']} call"
        return ThesisAlternative(name=name, draft=draft, sizing=sized["sizing"], contract=contract)
    except (IBKRError, ValueError, KeyError):
        return ThesisAlternative(name=name, reason="Required verified market or contract data is unavailable.")


def _stock(ctx, value, horizon):
    tick = Decimal(str(ctx["meta"]["min_tick"]))
    rows = ctx["opening"] if horizon == "intraday" else ctx["daily"]
    if not ctx["quote"]["entry_data_eligible"] or len(rows) < (3 if horizon == "intraday" else 20):
        raise ValueError
    if horizon == "intraday" and not ctx["bounds"][0] <= ctx["now"] < ctx["bounds"][1] - timedelta(minutes=5):
        raise ValueError
    high = _snap(max(Decimal(str(row["h"])) for row in rows), tick, ROUND_CEILING)
    stop = _snap(min(Decimal(str(row["l"])) for row in rows), tick, ROUND_FLOOR)
    trigger = high + tick
    entry = trigger + tick if tick <= ctx["policy"].chase else trigger
    if Decimal(str(ctx["quote"]["ask"])) > entry or high <= stop:
        raise ValueError
    risk = entry - stop
    return PlanDraft(conid=ctx["conid"], horizon=horizon, risk_budget=value.risk_budget,
                     trigger=trigger, entry=entry, stop=stop, targets=[entry + risk, entry + 2 * risk],
                     playbook="orb" if horizon == "intraday" else "bo")


async def _option(reads, ctx, value):
    quote = ctx["quote"]
    if not quote["entry_data_eligible"]:
        raise ValueError
    today = ctx["now"].astimezone(ET).date()
    minimum = (today + timedelta(days=7 if value.horizon == "intraday" else 21)).strftime("%Y%m%d")
    maximum = (today + timedelta(days=60)).strftime("%Y%m%d")
    expirations = await reads.data.option_expirations(value.symbol, ctx["conid"])
    expiry = next((e for e in sorted(expirations) if minimum <= e <= maximum), None)
    if expiry is None:
        raise ValueError
    strikes = (await reads.data.option_strikes(ctx["conid"], expiry))["call"]
    strike = min(strikes, key=lambda amount: (abs(amount - quote["ask"]), amount))
    contracts = await reads.data.option_contract_info(ctx["conid"], expiry, strike, "C")
    ids = {int(c["conid"]) for c in contracts if c.get("conid")}
    if len(ids) != 1:
        raise ValueError
    conid = ids.pop()
    meta = await reads.adapter.contract_metadata(conid)
    if meta.get("symbol") != value.symbol or meta.get("right") != "C" or str(meta.get("expiry"))[:8] != expiry:
        raise ValueError
    premium = await reads.quote_for(conid, meta)
    if not premium["entry_data_eligible"]:
        raise ValueError
    entry = _snap(Decimal(str(premium["ask"])), Decimal(str(meta["min_tick"])), ROUND_CEILING)
    return PlanDraft(conid=conid, instrument="option", horizon=value.horizon, entry=entry, risk_budget=value.risk_budget)


def _snap(value, tick, rounding):
    if tick <= 0:
        raise ValueError
    return (value / tick).to_integral_value(rounding=rounding) * tick


class Proposals:
    def __init__(self):
        self.items = {}

    def keep(self, proposal):
        self.items = {key: item for key, item in self.items.items() if item[0] > monotonic()}
        drafts = [alt.draft for alt in proposal.alternatives if alt.draft is not None]
        if drafts:
            if len(self.items) >= 32:
                self.items.pop(next(iter(self.items)))
            proposal.proposal_id = uuid4().hex
            self.items[proposal.proposal_id] = (monotonic() + 120, drafts)
        return proposal

    async def accept(self, db, proposal_id):
        expires, drafts = self.items.pop(proposal_id, (0, []))
        if expires <= monotonic():
            raise ValueError("Proposal expired or was already saved. Build a new one.")
        return await db.save_engine_plans_atomic([
            (str(uuid4()), None, draft.model_dump(mode="json")) for draft in drafts
        ])
