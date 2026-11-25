"""
Watchlist routes — IBKR watchlist sync.

Watchlists are managed entirely in IBKR (not stored locally).
We fetch them fresh each time — IBKR is the source of truth.

Endpoints:
  GET  /watchlist/lists                         — List all local watchlists
  POST /watchlist/import-tickers                — Create a local watchlist from pasted tickers (D58)
  GET  /watchlist/{watchlist_id}/instruments    — Instruments only (fast, no snapshot)
  GET  /watchlist/{watchlist_id}/quotes         — Live quotes for a set of conids

Phase 8.9 / Commit C split:
  The old single endpoint `GET /watchlist/{id}` bundled instruments AND
  market data snapshots in the same call. On watchlist switch this meant
  the sidebar skeleton blocked for ~1-8s while IBKR polled for quotes.
  We now split the work so names/company render immediately and quotes
  stream in as a second query.
"""

import asyncio
import logging
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query

from constants import DEFAULT_QUOTE_FIELDS_STR
from deps import get_product_data, get_instrument_identity, get_db
from exceptions import IBKRAuthError, IBKRConnectionError, IBKRRateLimitError, IBKRRequestError, SymbolNotFoundError
from models import WatchlistAddRequest, WatchlistCreateRequest, WatchlistTickerImportRequest
from services.tws_data import TwsDataService
from services.tws_field_values import _quote_val as _safe_float
from services.instrument_identity import InstrumentIdentityService

log = logging.getLogger("parallax.routers.watchlist")

router = APIRouter(prefix="/watchlist", tags=["watchlist"])


# Owner-pasted list import caps (D58): keeps one import and the local
# watchlist store bounded, and resolution work per request predictable.
_MAX_IMPORTED_LISTS = 20
_MAX_IMPORT_SYMBOLS = 200


@router.post("/import-tickers", status_code=201)
async def import_ticker_watchlist(
    body: WatchlistTickerImportRequest,
    db=Depends(get_db),
    ibkr: TwsDataService = Depends(get_product_data),
):
    """Create one local watchlist from pasted ticker symbols (D58).

    Repeatable: not gated on a one-time marker and writes none. All-or-
    nothing — every symbol must resolve to exactly one USD stock contract
    through TWS; any failure rejects the import and creates nothing.
    """
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Watchlist name is required")
    symbols = list(dict.fromkeys(
        symbol.strip().upper() for symbol in body.tickers if symbol.strip()
    ))
    if not symbols:
        raise HTTPException(status_code=422, detail="No ticker symbols were provided")
    if len(symbols) > _MAX_IMPORT_SYMBOLS:
        raise HTTPException(status_code=422, detail=f"At most {_MAX_IMPORT_SYMBOLS} symbols per import")
    if len(await db.local_watchlists()) >= _MAX_IMPORTED_LISTS:
        raise HTTPException(status_code=422, detail=f"At most {_MAX_IMPORTED_LISTS} local watchlists are supported")

    rows: list[dict] = []
    unresolved: list[str] = []
    for symbol in symbols:
        try:
            conid = await ibkr.get_conid(symbol, sec_type="STK")
            info = await ibkr.contract_info(conid)
        except (SymbolNotFoundError, IBKRRequestError):
            unresolved.append(symbol)
            continue
        rows.append({
            "conid": conid,
            "symbol": info.get("symbol") or symbol,
            "name": info.get("companyHeader") or "",
        })
    if unresolved:
        raise HTTPException(status_code=422, detail={
            "error": "symbols_not_resolved",
            "message": "Unresolved: " + ", ".join(unresolved),
            "unresolved": unresolved,
        })
    try:
        item = await db.create_local_watchlist_with_rows(name, rows)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="A watchlist with that name already exists") from exc
    return {"id": item["id"], "name": name, "row_count": len(rows)}


# Keep the per-request snapshot batch aligned with IBKR's practical limit.
# IBKR's /iserver/marketdata/snapshot handles ~50 conids comfortably before
# latency climbs.
_SNAPSHOT_BATCH_SIZE = 50


@router.get("/lists")
async def get_watchlists(
    ibkr: TwsDataService = Depends(get_product_data),
):
    """
    List all IBKR watchlists for the authenticated user.
    Returns [{id, name}, ...].
    """
    raw = await ibkr.get_watchlists()
    return [
        {"id": str(wl.get("id", "")), "name": wl.get("name", "Unnamed")}
        for wl in raw
        if isinstance(wl, dict) and wl.get("id")
    ]


@router.post("/lists", status_code=201)
async def create_watchlist(
    body: WatchlistCreateRequest,
    ibkr: TwsDataService = Depends(get_product_data),
):
    """Create a new IBKR watchlist (initially empty)."""
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Watchlist name is required")
    try:
        return await ibkr.create_watchlist(name)
    except IBKRAuthError:
        raise HTTPException(status_code=401, detail="Not authenticated with IBKR")
    except (IBKRConnectionError, IBKRRateLimitError, IBKRRequestError) as exc:
        raise HTTPException(status_code=502, detail=f"IBKR error: {exc.message}")


@router.delete("/lists/{watchlist_id}", status_code=204)
async def delete_watchlist(
    watchlist_id: str,
    ibkr: TwsDataService = Depends(get_product_data),
):
    """Delete an IBKR watchlist by id."""
    try:
        await ibkr.delete_watchlist(watchlist_id)
    except IBKRAuthError:
        raise HTTPException(status_code=401, detail="Not authenticated with IBKR")
    except (IBKRConnectionError, IBKRRateLimitError, IBKRRequestError) as exc:
        raise HTTPException(status_code=502, detail=f"IBKR error: {exc.message}")
    return None


@router.get("/membership")
async def get_watchlist_membership(
    conid: int = Query(..., description="IBKR contract ID to look up"),
    ibkr: TwsDataService = Depends(get_product_data),
):
    """
    Return all watchlist IDs that contain the given conid.
    Checks every watchlist concurrently via asyncio.gather.
    """
    all_watchlists = await ibkr.get_watchlists()

    async def _check(wl: dict) -> str | None:
        wl_id = str(wl.get("id", ""))
        if not wl_id:
            return None
        try:
            items = await ibkr.get_watchlist_items(wl_id)
        except Exception as exc:
            log.warning("membership check failed for watchlist=%s: %s", wl_id, exc)
            return None
        for item in items:
            if isinstance(item, dict):
                raw = item.get("C") or item.get("conid")
                try:
                    if raw and int(raw) == conid:
                        return wl_id
                except (TypeError, ValueError):
                    pass
        return None

    results = await asyncio.gather(
        *[_check(wl) for wl in all_watchlists if isinstance(wl, dict)],
    )
    return {
        "conid": conid,
        "watchlist_ids": [r for r in results if r is not None],
    }


@router.post("/{watchlist_id}/instruments")
async def add_watchlist_instrument(
    watchlist_id: str,
    body: WatchlistAddRequest,
    ibkr: TwsDataService = Depends(get_product_data),
):
    """
    Add a conid to an IBKR watchlist.
    Returns {added: bool, conid: int} — added=False means it was already present.
    """
    all_watchlists = await ibkr.get_watchlists()
    watchlist_name = next(
        (wl.get("name", "") for wl in all_watchlists
         if isinstance(wl, dict) and str(wl.get("id", "")) == watchlist_id),
        None,
    )
    if watchlist_name is None:
        raise HTTPException(status_code=404, detail=f"Watchlist {watchlist_id!r} not found")

    added = await ibkr.add_to_watchlist(watchlist_id, watchlist_name, body.conid)
    return {"added": added, "conid": body.conid}


@router.delete("/{watchlist_id}/instruments/{conid}")
async def remove_watchlist_instrument(
    watchlist_id: str,
    conid: int,
    ibkr: TwsDataService = Depends(get_product_data),
):
    """
    Remove a conid from an IBKR watchlist.
    Returns {removed: bool, conid: int} — removed=False means it wasn't present.
    """
    all_watchlists = await ibkr.get_watchlists()
    watchlist_name = next(
        (wl.get("name", "") for wl in all_watchlists
         if isinstance(wl, dict) and str(wl.get("id", "")) == watchlist_id),
        None,
    )
    if watchlist_name is None:
        raise HTTPException(status_code=404, detail=f"Watchlist {watchlist_id!r} not found")

    removed = await ibkr.remove_from_watchlist(watchlist_id, watchlist_name, conid)
    return {"removed": removed, "conid": conid}


@router.get("/{watchlist_id}/instruments")
async def get_watchlist_instruments(
    watchlist_id: str,
    ibkr: TwsDataService = Depends(get_product_data),
    identity: InstrumentIdentityService = Depends(get_instrument_identity),
):
    """
    Fetch instruments in a specific IBKR watchlist WITHOUT market data.
    Returns symbol, companyName, and conid only — fast (no snapshot poll).

    The frontend uses this to paint watchlist rows immediately on switch,
    then calls GET /watchlist/{id}/quotes to backfill prices.
    """
    all_watchlists = await ibkr.get_watchlists()
    watchlist_name = ""
    for wl in all_watchlists:
        if isinstance(wl, dict) and str(wl.get("id", "")) == watchlist_id:
            watchlist_name = wl.get("name", "")
            break

    raw_instruments = await ibkr.get_watchlist_items(watchlist_id)
    if not raw_instruments:
        return {"id": watchlist_id, "name": watchlist_name, "items": []}

    log.debug(
        "[watchlist] %s: %d raw instruments", watchlist_id, len(raw_instruments)
    )

    items: list[dict] = []
    for inst in raw_instruments:
        if not isinstance(inst, dict):
            # IBKR occasionally injects bare strings (section headers)
            # into instrument lists — skip them rather than crash.
            continue

        normalized = identity.normalize_watchlist_identity(inst)
        if normalized is None:
            continue

        items.append(normalized)
        await identity.cache_watchlist_identity(inst)

    return {"id": watchlist_id, "name": watchlist_name, "items": items}


@router.get("/{watchlist_id}/quotes")
async def get_watchlist_quotes(
    watchlist_id: str,  # noqa: ARG001 — reserved for future per-watchlist auth
    conids: str = Query(..., description="Comma-separated list of conids"),
    ibkr: TwsDataService = Depends(get_product_data),
):
    """
    Fetch live quote snapshots for a pre-known list of conids.
    Called by the frontend after /instruments to backfill prices.

    The `watchlist_id` is part of the path purely for locality with
    /instruments — snapshots themselves are watchlist-agnostic.
    """
    # Parse + validate conids once up front.
    parsed: list[int] = []
    for raw in conids.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            parsed.append(int(raw))
        except ValueError:
            continue

    if not parsed:
        return {"items": []}

    items: list[dict] = []
    for i in range(0, len(parsed), _SNAPSHOT_BATCH_SIZE):
        batch = parsed[i:i + _SNAPSHOT_BATCH_SIZE]
        snapshot_map: dict[int, dict] = {}

        try:
            snapshots = await ibkr.snapshot(
                conids=batch,
                fields=DEFAULT_QUOTE_FIELDS_STR,
            )
            for snap in snapshots:
                c = snap.get("conid")
                if c is None:
                    continue
                try:
                    snapshot_map[int(c)] = snap
                except (TypeError, ValueError):
                    continue
        except IBKRAuthError:
            log.warning("Auth error fetching watchlist quotes — session may have expired")
            raise
        except IBKRRateLimitError:
            log.warning("Rate-limited fetching watchlist quotes")
            raise
        except (IBKRConnectionError, IBKRRequestError) as exc:
            log.warning("Failed to fetch watchlist quotes batch: %s", exc)
            # Fall through with empty snapshot_map — the UI shows `--` for
            # this batch rather than failing the whole request.

        for conid in batch:
            snap = snapshot_map.get(conid, {})
            items.append({
                "conid": conid,
                "lastPrice": _safe_float(snap.get("31")),
                "changePercent": _safe_float(snap.get("83")),
                "changeAmount": _safe_float(snap.get("82")),
                "market_data_type": snap.get("market_data_type", "unknown"),
                "received_at": snap.get("received_at"),
                "freshness": snap.get("freshness", "unknown"),
                "entry_data_eligible": snap.get("entry_data_eligible", False),
            })

    return {"items": items}
