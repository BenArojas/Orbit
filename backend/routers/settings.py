"""
Settings Router — Phase 6.5

Exposes the `settings` key/value table over HTTP so the frontend can
toggle global preferences without poking SQLite directly.

Endpoints:
  GET    /settings                 — list all settings (key → value)
  GET    /settings/{key}           — single setting (404 if missing)
  PUT    /settings/{key}           — upsert a setting
"""

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from domain.rs_source import validate_custom_rs_url
from deps import get_db
from services.db import DatabaseService

log = logging.getLogger("parallax.settings")
router = APIRouter(prefix="/settings", tags=["settings"])


# Keys the frontend is allowed to PUT. Keep in sync with `useSettingsStore`
# (src/store/settings.ts) and the defaults seeded in DatabaseService.seed_defaults.
_ALLOWED_SETTINGS: frozenset[str] = frozenset({
    "scan_interval",        # Scanner polling interval (seconds)
    "default_timeframe",    # Default chart timeframe
    "default_period",       # Default chart period
    "notifications_enabled",  # Global toggle for desktop notifications
    "theme_mode",           # Phase 8.9+: 'dark' | 'light'
    "orbit.sector_etf_overrides",  # D57: owner sector-ETF overrides (JSON {symbol: ETF})
    "orbit.rs_source_url",  # Optional custom HTTPS CSV URL for RS leaders
})


class SettingUpdate(BaseModel):
    """Body for PUT /settings/{key} — a single value string."""
    value: str


@router.get("")
async def get_all_settings(db: DatabaseService = Depends(get_db)) -> dict[str, Any]:
    """Return every row in the settings table as {key: value}."""
    return await db.get_all_settings()


@router.get("/{key}")
async def get_setting(key: str, db: DatabaseService = Depends(get_db)) -> dict[str, Any]:
    """Return a single setting. 404 if the key is not present."""
    value = await db.get_setting(key)
    if value is None:
        raise HTTPException(status_code=404, detail=f"Setting '{key}' not found")
    return {"key": key, "value": value}


@router.put("/{key}")
async def put_setting(
    key: str,
    body: SettingUpdate,
    db: DatabaseService = Depends(get_db),
) -> dict[str, Any]:
    """Upsert a single setting. Only known setting keys are accepted."""
    if key not in _ALLOWED_SETTINGS:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown setting '{key}'. Allowed: {sorted(_ALLOWED_SETTINGS)}",
        )
    if key == "orbit.rs_source_url":
        try:
            validate_custom_rs_url(body.value)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
    await db.set_setting(key, body.value)
    log.info("Setting '%s' updated to '%s'", key, body.value)
    return {"key": key, "value": body.value}
