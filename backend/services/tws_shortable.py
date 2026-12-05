"""IBKR generic tick 236 (ShortableShares) preflight reader."""
from __future__ import annotations

import asyncio
import logging
from ib_async import Contract

log = logging.getLogger("services.tws_shortable")


def classify_shortable_shares(available_shares: float | None, needed_qty: int) -> dict:
    """Classify IBKR tick 236 ShortableShares against planned quantity."""
    if available_shares is None or available_shares < 0:
        return {
            "available_shares": None,
            "status": "unavailable",
            "eligible": False,
            "message": "Short locate availability could not be verified from IBKR.",
        }
    avail_int = int(available_shares)
    if avail_int < max(1, needed_qty):
        return {
            "available_shares": avail_int,
            "status": "unavailable",
            "eligible": False,
            "message": f"Only {avail_int:,} shares available to short; plan needs {needed_qty:,}.",
        }
    status = "hard_to_borrow" if avail_int < max(1000, needed_qty * 5) else "shortable"
    return {
        "available_shares": avail_int,
        "status": status,
        "eligible": True,
        "message": f"{avail_int:,} shares available to short.",
    }


async def read_shortable_shares(adapter, conid: int, metadata: dict, needed_qty: int) -> dict:
    """Request IBKR generic tick 236 (ShortableShares) for a USD stock contract."""
    if hasattr(adapter, "shortable_shares"):
        raw = await adapter.shortable_shares(conid)
        return classify_shortable_shares(raw, needed_qty)
    ib = getattr(adapter, "_ib", None)
    if ib is None or not adapter.is_connected():
        return classify_shortable_shares(None, needed_qty)
    contract = Contract(
        conId=conid,
        symbol=str(metadata.get("symbol") or ""),
        secType="STK",
        exchange="SMART",
        currency="USD",
    )
    ticker = None
    try:
        ticker = ib.reqMktData(contract, genericTickList="236", snapshot=False, regulatorySnapshot=False)
        for _ in range(10):
            val = getattr(ticker, "shortableShares", None)
            if val is not None and val == val and val >= 0:
                return classify_shortable_shares(float(val), needed_qty)
            await asyncio.sleep(0.15)
        return classify_shortable_shares(None, needed_qty)
    except (RuntimeError, OSError, ValueError, asyncio.TimeoutError) as exc:
        log.warning("ShortableShares tick 236 read failed for conid %s: %r", conid, exc)
        return classify_shortable_shares(None, needed_qty)
    finally:
        if ticker is not None:
            try:
                ib.cancelMktData(contract)
            except Exception:
                pass
