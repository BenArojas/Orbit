import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from deps import get_db, get_scanner, get_tws_adapter
from services.db import DatabaseService
from services.scanner import ScannerService

log = logging.getLogger("parallax.routers.health")
router = APIRouter(prefix="/health", tags=["health"])


# ── Individual check helpers ──────────────────────────────────────────────────

def _check_scanner(scanner: ScannerService) -> dict:
    s = scanner.status()
    running = s.get("running", False)
    waiting = s.get("waiting_for_auth", False)
    last_run = s.get("last_run_at")  # ISO string or None

    if waiting:
        return {
            "ok": False,
            "label": "Scanner",
            "message": "Waiting for IBKR authentication before scanning.",
            "severity": "warning",
        }
    if not running:
        return {
            "ok": False,
            "label": "Scanner",
            "message": "Background scanner is not running.",
            "severity": "warning",
        }

    if last_run:
        try:
            dt = datetime.fromisoformat(last_run)
            # Make timezone-aware if naive
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age_s = (datetime.now(timezone.utc) - dt).total_seconds()
            age_min = int(age_s // 60)
            time_str = f"{age_min}m ago" if age_min > 0 else "just now"
            msg = f"Running — last scan {time_str}."
        except ValueError:
            msg = "Running."
    else:
        msg = "Running — no scans completed yet."

    return {
        "ok": True,
        "label": "Scanner",
        "message": msg,
        "severity": "ok",
    }


async def _check_database(db: DatabaseService) -> dict:
    try:
        # Lightweight read — just fetch one setting
        await db.get_setting("scan_interval")
        return {
            "ok": True,
            "label": "Database",
            "message": "SQLite database is accessible.",
            "severity": "ok",
        }
    except Exception as exc:  # noqa: BLE001 — intentional catch-all for health probe
        log.warning("Health DB check failed: %s", exc)
        return {
            "ok": False,
            "label": "Database",
            "message": "Database query failed — the app may not function correctly.",
            "severity": "error",
        }


async def _check_triggers(db: DatabaseService) -> dict:
    try:
        rules = await db.get_trigger_rules()
        enabled = [r for r in rules if r.get("enabled", False)]
        total = len(rules)
        n_enabled = len(enabled)

        if total == 0:
            return {
                "ok": True,
                "label": "Trigger Rules",
                "message": "No trigger rules configured.",
                "severity": "ok",
            }
        return {
            "ok": True,
            "label": "Trigger Rules",
            "message": f"{n_enabled} of {total} rule{'s' if total != 1 else ''} active.",
            "severity": "ok",
        }
    except Exception as exc:  # noqa: BLE001
        log.warning("Health trigger check failed: %s", exc)
        return {
            "ok": False,
            "label": "Trigger Rules",
            "message": "Could not read trigger rules from database.",
            "severity": "warning",
        }


# ── Endpoint ──────────────────────────────────────────────────────────────────

@router.get("/details")
async def health_details(adapter=Depends(get_tws_adapter), scanner=Depends(get_scanner), db=Depends(get_db)):
    connected = adapter.is_connected()
    checks = [
        {"ok": connected, "label": "TWS / IB Gateway", "severity": "ok" if connected else "error",
         "message": "Connected." if connected else "Disconnected."},
        _check_scanner(scanner), await _check_database(db), await _check_triggers(db),
    ]
    severities = {check["severity"] for check in checks}
    return {
        "source": "tws", "authenticated": connected, "checks": checks,
        "overall": "error" if "error" in severities else "warning" if "warning" in severities else "ok",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
