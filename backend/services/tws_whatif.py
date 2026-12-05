"""IBKR whatIfOrder margin and commission preview with safe non-fatal fallback."""
from __future__ import annotations

import asyncio
import logging

from models.options_copilot import WhatIfPreview
from services.tws_field_values import _IBKR_UNSET

log = logging.getLogger("services.tws_whatif")


def _clean_metric(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none"}:
        return None
    try:
        numeric = float(text)
    except ValueError:
        return text
    if numeric >= _IBKR_UNSET * 0.9:
        return None
    return f"{numeric:.2f}"


async def preview_what_if(
    adapter,
    *,
    conid: int,
    metadata: dict,
    legs: list[dict],
    timeout_sec: float = 3.0,
) -> WhatIfPreview:
    """Run ib.whatIfOrderAsync for the entry leg to preview margin & commission."""
    ib = getattr(adapter, "_ib", None)
    what_if_fn = getattr(ib, "whatIfOrderAsync", None)
    if not callable(what_if_fn) or not adapter.is_connected() or not legs:
        return WhatIfPreview(status="unavailable")
    account = adapter.connected_account_id()
    if not account:
        return WhatIfPreview(status="unavailable")
    try:
        contract, order = adapter._engine_orders.build_whatif_entry(
            conid=conid, metadata=metadata, legs=legs, account=account
        )
        order.whatIf = True
        state = await asyncio.wait_for(what_if_fn(contract, order), timeout=timeout_sec)
    except Exception as exc:
        log.debug("whatIfOrder preview unavailable for conid %s: %s", conid, exc)
        return WhatIfPreview(status="unavailable")
    if state is None:
        return WhatIfPreview(status="unavailable")
    return WhatIfPreview(
        status="available",
        init_margin_change=_clean_metric(getattr(state, "initMarginChange", None)),
        maint_margin_change=_clean_metric(getattr(state, "maintMarginChange", None)),
        equity_with_loan_change=_clean_metric(getattr(state, "equityWithLoanChange", None)),
        commission=_clean_metric(getattr(state, "commission", None)),
        min_commission=_clean_metric(getattr(state, "minCommission", None)),
        max_commission=_clean_metric(getattr(state, "maxCommission", None)),
        commission_currency=getattr(state, "commissionCurrency", None) or None,
        warning_text=getattr(state, "warningText", None) or None,
    )
