import asyncio
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import secrets

from constants.index_contracts import is_supported_index
from domain.option_management import (
    TERMINAL_OPTION_EXIT, option_exit_ref, read_option_exit_token, reconcile_option_exit, sign_option_exit,
    verified_option_exit_market,
)
from domain.option_positions import reconcile_option, reconciled_exit_units
from exceptions import IBKRError
from models.option_management import (
    CancelOptionExit, ConfirmedOptionExit, OptionExitPreview, OptionExitRequest, OptionExitResult, OptionExitStatus,
)
from models.plan_engine import PlanDraft
from services.live_options import load_exit_scope, managed_exit_evidence
from services.option_comparison import _expiry_cutoff
from services.plan_live import _plan_lock
from services.plan_preflight import verify_engine_contract
from services.plan_store import PlanConflict
from services.plan_values import number
from services.tws_errors import TwsPlaceOrderGuardError

_SECRET = secrets.token_bytes(32)
_PREVIEW_TTL = timedelta(seconds=30)


def _account_hash(account: str) -> str:
    return sha256(account.encode()).hexdigest()


def _value(decimal: Decimal) -> str:
    return format(decimal.normalize(), "f")


def _contracts(draft: PlanDraft) -> list[int]:
    return [draft.conid, draft.spread.short_conid] if draft.spread else [draft.conid]


def _working_record(records):
    return next((record for record in records if record["status"] not in TERMINAL_OPTION_EXIT), None)


def _fill_position(scope, record, account):
    evidence = scope.position_evidence.get(record["plan_id"])
    if not evidence or scope.account != account or evidence.ownership_reason:
        return None, False
    executed = reconciled_exit_units(evidence, record["order_ref"])
    position = reconcile_option(evidence)
    verified = executed is not None and position.state in {"open", "closed"} and (
        position.quantity == record["open_quantity"] - executed
    )
    return executed, verified


def _register_leg(record):
    result = {"order_ref": record["order_ref"], "conid": record["contract_ids"][0], "role": "option_exit",
              "action": "SELL", "order_type": "LMT", "price": record["limit_price"], "quantity": record["quantity"]}
    if len(record["contract_ids"]) == 2:
        result.update(sec_type="BAG", combo_conids=record["contract_ids"])
    else:
        result["sec_type"] = "OPT"
    return result


def _compare_quote(quotes, now):
    try:
        return verified_option_exit_market(quotes, now)
    except ValueError as exc:
        raise PlanConflict(str(exc)) from exc


def _limit_details(request, position, metadata):
    try:
        tick = max(number(contract.get("min_tick")) for contract in metadata)
    except ValueError as exc:
        raise PlanConflict("The broker did not verify the option price increment.") from exc
    if tick <= 0:
        raise PlanConflict("The broker did not verify the option price increment.")
    if request.limit_price % tick:
        raise PlanConflict(f"Align the limit to the verified {tick:f} price increment.")
    if position.state != "open" or position.quantity is None or position.entry_debit is None:
        raise PlanConflict(position.attention_reason or "There is no verified open option position to close.")
    if request.quantity > position.quantity:
        raise PlanConflict("Exit quantity exceeds the verified open position.")
    if len(position.legs) == 2 and request.limit_price > abs(position.legs[0].strike - position.legs[1].strike):
        raise PlanConflict("The exit credit cannot exceed the spread width.")
    return tick


def _check_expirations(metadata, now):
    for contract in metadata:
        sec_type = "IND" if is_supported_index(contract.get("symbol") or "") else "STK"
        cutoff = _expiry_cutoff(str(contract.get("expiry") or "")[:8], sec_type, contract.get("trading_class"))
        if cutoff is None or now >= cutoff:
            raise PlanConflict("The option has expired or its trading cutoff could not be verified.")


class OptionManagementService:
    def __init__(self, engine):
        self.engine, self.db, self.adapter = engine, engine.db, engine.adapter

    async def preview_option_exit(self, request: OptionExitRequest) -> OptionExitPreview:
        async with _plan_lock(request.plan_id):
            account = self.adapter.assert_paper_identity()
            if _working_record(await self.db.option_exit_records(request.plan_id)):
                raise PlanConflict("An option exit is pending. Check its broker status first.")
            prepared = await self._prepare(request, account)
            return self._preview(prepared)

    def _preview(self, prepared):
        expires_at = self.engine.now() + _PREVIEW_TTL
        remaining = prepared["open_quantity"] - prepared["quantity"]
        limit, entry = Decimal(prepared["limit_price"]), Decimal(prepared["entry_debit"])
        token = sign_option_exit({**prepared, "expires_at": expires_at.isoformat()}, _SECRET)
        return OptionExitPreview(**prepared, remaining_quantity=remaining, gross_proceeds=limit * prepared["quantity"] * 100,
                                 gross_pnl=(limit - entry) * prepared["quantity"] * 100, remaining_debit=entry * remaining * 100,
                                 expires_at=expires_at, preview_token=token)

    async def _prepare(self, request, account):
        plan = await self.engine.plan(request.plan_id)
        draft = PlanDraft.model_validate(plan["draft"])
        if draft.instrument not in {"option", "option_spread"} or draft.direction != "long":
            raise PlanConflict("Only verified Orbit long options and debit verticals are supported.")
        ids = _contracts(draft)
        route = await self.adapter.managed_option_exit_exchange(account, ids)
        metadata = await asyncio.gather(*(self.adapter.contract_metadata(conid) for conid in ids))
        verify_engine_contract(metadata[0], draft, short_metadata=metadata[1] if len(ids) == 2 else None)
        await self.adapter.refresh_open_orders()
        quotes = await asyncio.gather(*(self.adapter.get_quote(conid, contract_info=meta) for conid, meta in zip(ids, metadata)))
        await self.adapter.flush_storage()
        scope = await load_exit_scope(self.engine)
        if scope.account != account or self.adapter.assert_paper_identity() != account:
            raise PlanConflict("The paper account changed. Preview again.")
        evidence = managed_exit_evidence(scope, request.plan_id)
        evidence.contracts = dict(zip(ids, metadata))
        position = reconcile_option(evidence)
        _check_expirations(metadata, self.engine.now())
        bid, ask = _compare_quote(quotes, self.engine.now())
        tick = _limit_details(request, position, metadata)
        return {"plan_id": request.plan_id, "revision": plan["revision"], "account_hash": _account_hash(account),
                "contract_ids": ids, "symbol": metadata[0].get("symbol") or position.symbol, "exchange": route, "quantity": request.quantity,
                "open_quantity": int(position.quantity), "limit_price": _value(request.limit_price), "min_tick": _value(tick),
                "entry_debit": _value(position.entry_debit), "bid": _value(bid), "ask": _value(ask)}

    async def submit_option_exit(self, request: ConfirmedOptionExit) -> OptionExitResult:
        async with _plan_lock(request.plan_id):
            account = self.adapter.assert_paper_identity()
            plan = await self.engine.plan(request.plan_id)
            ref = option_exit_ref(request.plan_id, plan["revision"], request.idempotency_key)
            records = await self.db.option_exit_records(request.plan_id)
            existing = next((record for record in records if record["order_ref"] == ref), None)
            if existing:
                if existing["account_hash"] != _account_hash(account) or existing["quantity"] != request.quantity or (
                    Decimal(existing["limit_price"]) != request.limit_price
                ):
                    raise PlanConflict("This confirmation key belongs to different exit terms.")
                return await self._observe(existing, account)
            if _working_record(records):
                raise PlanConflict("An option exit is pending. Check its broker status first.")
            checked = read_option_exit_token(request.preview_token, _SECRET, self.engine.now())
            if checked is None:
                raise PlanConflict("This preview expired. Preview the exit again.")
            expires_at = checked.pop("expires_at")
            prepared = await self._prepare(request, account)
            if self.engine.now() >= datetime.fromisoformat(expires_at):
                raise PlanConflict("This preview expired during the broker recheck. Preview the exit again.")
            if prepared != checked:
                raise PlanConflict("The order, paper position or quote changed. Preview again.")
            record = {**prepared, "order_ref": ref, "status": "reserved", "confirmation_expires_at": expires_at}
            claimed, stored = await self.db.claim_option_exit(request.plan_id, plan["revision"], record, _register_leg(record))
            return await self._send(stored, account) if claimed else await self._observe(stored, account)

    async def _send(self, record, account):
        ref = record["order_ref"]
        try:
            receipt = await self.adapter.submit_managed_option_exit(record, account)
        except TwsPlaceOrderGuardError as exc:
            await self.db.update_option_exit(ref, {"status": "not_sent", "reason": exc.error_code})
            raise
        except (IBKRError, RuntimeError, TimeoutError):
            observed = {"status": "uncertain", "reason": "The broker did not confirm receipt. Check IBKR. Orbit will not resend."}
        else:
            observed = reconcile_option_exit(record, receipt, Decimal(0), True)
        return OptionExitResult(**(await self.db.update_option_exit(ref, observed)))

    async def _observe(self, record, account) -> OptionExitResult:
        if record["status"] in TERMINAL_OPTION_EXIT:
            return OptionExitResult(**record)
        try:
            receipt = await self.adapter.managed_option_exit_observation(record, account)
            await self.adapter.flush_storage()
            scope = await load_exit_scope(self.engine)
            executed, verified = _fill_position(scope, record, account)
            changed = reconcile_option_exit(record, receipt, executed, verified)
        except (IBKRError, RuntimeError, TimeoutError, TwsPlaceOrderGuardError):
            changed = {"status": "uncertain", "can_cancel": False, "reason": "Broker order status is unavailable. Check IBKR."}
        if any(record.get(key) != value for key, value in changed.items()):
            record = await self.db.update_option_exit(record["order_ref"], changed)
        return OptionExitResult(**record)

    async def option_exit_status(self, plan_id: str) -> OptionExitStatus:
        draft = PlanDraft.model_validate((await self.engine.plan(plan_id))["draft"])
        try:
            account = self.adapter.assert_paper_identity()
        except TwsPlaceOrderGuardError:
            return OptionExitStatus(available=False, reason="Option management requires a verified paper connection.")
        if draft.instrument not in {"option", "option_spread"}:
            return OptionExitStatus(available=False)
        records = await self.db.option_exit_records(plan_id)
        if not self._same_paper_account(account):
            return OptionExitStatus(available=False)
        if not records or records[0]["account_hash"] != _account_hash(account):
            return OptionExitStatus(available=not records, reason="The paper account does not match the exit record." if records else None)
        async with _plan_lock(plan_id):
            current = (await self.db.option_exit_records(plan_id))[0]
            if current["account_hash"] != _account_hash(account):
                return OptionExitStatus(available=False)
            observed = await self._observe(current, account)
            return OptionExitStatus(available=True, active=observed) if self._same_paper_account(account) else OptionExitStatus(available=False)

    def _same_paper_account(self, account) -> bool:
        try:
            return self.adapter.assert_paper_identity() == account
        except TwsPlaceOrderGuardError:
            return False

    async def cancel_option_exit(self, request: CancelOptionExit) -> OptionExitResult:
        async with _plan_lock(request.plan_id):
            account = self.adapter.assert_paper_identity()
            records = await self.db.option_exit_records(request.plan_id)
            record = next((row for row in records if row["order_ref"] == request.order_ref), None)
            if record is None or record["account_hash"] != _account_hash(account):
                raise PlanConflict("The option exit belongs to a different order or paper account.")
            current = await self._observe(record, account)
            if current.status in TERMINAL_OPTION_EXIT or current.status == "cancel_pending":
                return current
            if not current.can_cancel or current.order_id is None:
                raise PlanConflict("The managed order is not verified as working. Check IBKR.")
            if not await self.db.reserve_option_exit_cancel(request.order_ref):
                return await self._observe(record, account)
            try:
                self.adapter.cancel_managed_option_exit(record, account, current.order_id)
            except (IBKRError, RuntimeError, TimeoutError, TwsPlaceOrderGuardError):
                changed = {"status": "uncertain", "can_cancel": False,
                           "reason": "Cancellation is unconfirmed. Check IBKR before taking further action."}
            else:
                changed = {"status": "cancel_pending", "can_cancel": False, "reason": "Waiting for broker cancellation."}
            return OptionExitResult(**(await self.db.update_option_exit(request.order_ref, changed)))
