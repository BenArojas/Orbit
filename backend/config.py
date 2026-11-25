"""
Orbit backend configuration — all settings in one place.
No .env file needed for v1 (everything is local).
"""

import os

# Orbit backend
BACKEND_HOST = os.getenv("BACKEND_HOST", "localhost")
BACKEND_PORT = int(os.getenv("BACKEND_PORT", "8000"))

# Tauri dev server (for CORS in development)
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:1420")

# Tauri production webview origin — requests come from tauri://localhost when
# the app is packaged. run.py sets FRONTEND_ORIGIN to this value at startup,
# but we keep it here as a constant so main.py can always allow both origins.
TAURI_ORIGIN = "tauri://localhost"

# SQLite. The default filename remains parallax.db until the storage migration
# is handled as a release-packaging task.
SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", "parallax.db")

# Sectors result cache TTL (Phase 8 / Task 2.3).
# Each /sectors/* endpoint fans out to ~11 IBKR history calls and takes
# 30–43s on a cold start.  Cache the result server-side so a second page
# load within this window is served instantly from memory.  Frontend polls
# at 5-minute cadence anyway, so 60s gives meaningful relief without
# serving stale data to users who are actively watching.
# Set to 0 to disable caching (always compute fresh).
SECTORS_CACHE_TTL_SEC = int(os.getenv("PARALLAX_SECTORS_CACHE_TTL_SEC", "60"))

# Request-logging middleware toggle (Phase 8 / Task 4.2).
# When enabled, RequestLoggingMiddleware writes every HTTP + WS event to
# backend/logs/requests.log (rotating JSONL, 10 MB × 5 backups).
# Useful for dev tuning (HAR-style analysis without a browser); wasteful
# in packaged production builds where disk writes serve no purpose.
#
# Default: on when BACKEND_PORT == 8000 (standard dev server), off otherwise.
# Override by setting PARALLAX_REQUEST_LOG=1 (force on) or =0 (force off).
def _default_request_log() -> bool:
    explicit = os.getenv("PARALLAX_REQUEST_LOG")
    if explicit is not None:
        return explicit.strip() not in ("0", "false", "False", "no", "")
    return BACKEND_PORT == 8000

REQUEST_LOG_ENABLED: bool = _default_request_log()
