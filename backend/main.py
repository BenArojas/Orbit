"""
Orbit backend — FastAPI application entrypoint.

This is the Python sidecar that Tauri launches automatically.
It owns all communication with IBKR and SQLite.
The React frontend talks exclusively to this server.

Run in dev mode:
    cd backend
    uv run uvicorn main:app --reload --port 8000
"""

import logging

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware

from config import FRONTEND_ORIGIN, TAURI_ORIGIN, REQUEST_LOG_ENABLED
from models.agent_runtime import DEFAULT_MODELS
from exceptions import (
    GatewayError,
    IBKRAuthError,
    IBKRConnectionError,
    IBKRRateLimitError,
    IBKRRequestError,
    ParallaxError,
    ScreenerError,
)
from services.agent_keychain import KeyStore
from services.agent_checkpoint_store import AgentCheckpointStore
from services.analytics_snapshot import AnalyticsSnapshotStore
from services.rag_embeddings import RagEmbeddingClient
from services.rag_indexer import RagLazyIndexer
from services.rag_store import RagStore
from services.agent_checkins import CheckIns
from services.agent_mcp_reads import MarketReads
from services.agent_mcp_transport import start_mcp, stop_mcp
from services.agent_challenge import ComparisonChallengeService
from services.agent_provider import Provider
from services.agent_thesis_plans import Proposals
from services.tws_broker_adapter import TwsBrokerAdapter
from services.tws_data import TwsDataService
from services.db import DatabaseService
from services.templates import seed_builtin_templates
from services.sectors import SectorService
from services.market_assessment import MarketAssessmentService
from services.scanner import ScannerService
from services.rs_leaders import RSLeadersService
from services.themes_service import ThemesService
from services.instrument_identity import InstrumentIdentityService
from sidecar_security import SidecarSecurityMiddleware, launch_secret

# ── Logging setup (must be first) ────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
# Keep response and request details out of upstream access logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("parallax")

# ── App version ──────────────────────────────────────────────

APP_VERSION = "0.1.0"


# ── Lifespan (startup / shutdown) ────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Creates the IBKR service singleton on startup.
    Cleans everything up on shutdown.
    """
    log.info("Orbit backend starting (v%s)...", APP_VERSION)

    tws_adapter = TwsBrokerAdapter()
    app.state.tws_adapter = tws_adapter

    # Initialize SQLite database (Step 1.4)
    db = DatabaseService()
    await db.initialize()
    await db.seed_defaults()
    await seed_builtin_templates(db)
    app.state.db = db

    data = TwsDataService(tws_adapter, db)
    app.state.product_data = data
    tws_adapter.attach_storage(db)

    # Create the sector service singleton (Step 3.3–3.4)
    # Must be a singleton so the conid cache persists across requests
    app.state.sectors = SectorService(data)
    app.state.market_assessment = MarketAssessmentService(data)
    app.state.rs_leaders = RSLeadersService(data, InstrumentIdentityService(db), db=db)
    app.state.themes = ThemesService(data, db, app.state.rs_leaders)

    # Background trigger scanner (Phase 6.1 / 6.2)
    # Evaluates active trigger rules every N minutes while the app is open.
    scanner = ScannerService(ibkr=data, db=db)
    app.state.scanner = scanner

    # Wire scanner hits → WebSocket broadcast so the frontend can show
    # desktop notifications and update the alert log in real time (Phase 6.5).
    # Import inside lifespan to avoid circular module-level deps.
    from routers.ws import broadcast as ws_broadcast

    async def _on_trigger_fired(
        hit_id: int,
        rule: dict,
        target: dict,
        condition_values: list[dict],
    ) -> None:
        await ws_broadcast({
            "type": "trigger_alert",
            "hit_id": hit_id,
            "rule_id": rule["id"],
            "rule_name": rule.get("name"),
            "symbol": target.get("symbol", ""),
            "conid": target["conid"],
            "watchlist_name": rule.get("watchlist_name"),
            "ibkr_mirror_target": rule.get("ibkr_mirror_target"),
            "condition_values": condition_values,
        })

    scanner.on_trigger_fired = _on_trigger_fired
    from services.catalyst_service import CatalystService
    from services.stream_alert_engine import StreamAlertEngine

    app.state.catalysts = CatalystService(tws_adapter, db)
    stream_alerts = StreamAlertEngine(tws_adapter, db, scanner)
    scanner.stream_alerts = stream_alerts
    app.state.stream_alerts = stream_alerts
    stream_alerts.start()
    scanner.start()

    app.state.agent_keys = {provider: KeyStore(provider) for provider in DEFAULT_MODELS}
    app.state.agent_provider = Provider()
    app.state.agent_comparison_challenge = ComparisonChallengeService(provider=app.state.agent_provider)
    app.state.agent_market = MarketReads(
        data, tws_adapter, db=db, rs=app.state.rs_leaders,
        assessment=app.state.market_assessment, themes=app.state.themes,
    )
    app.state.agent_proposals = Proposals()
    app.state.agent_checkins = CheckIns()
    app.state.agent_checkpoints = AgentCheckpointStore()
    await app.state.agent_checkpoints.open()
    app.state.rag_store = RagStore()
    await app.state.rag_store.open()
    app.state.rag_embeddings = RagEmbeddingClient()
    app.state.rag_indexer = RagLazyIndexer(app.state.rag_store, app.state.rag_embeddings)
    app.state.analytics_snapshot = AnalyticsSnapshotStore()
    try:
        app.state.agent_mcp = await start_mcp(app.state.agent_market)
    except (OSError, ValueError):
        app.state.agent_mcp = None
        log.warning("Agent market listener is unavailable")
    log.info("Backend ready. Waiting for frontend connections.")
    try:
        yield
    finally:
        await app.state.agent_comparison_challenge.aclose()
        await app.state.agent_checkpoints.close()
        await app.state.rag_store.close()
        if app.state.agent_mcp:
            await stop_mcp(app.state.agent_mcp)

    # Shutdown
    log.info("Orbit backend shutting down...")
    await stream_alerts.stop()
    await scanner.stop()
    await tws_adapter.disconnect()
    await tws_adapter.flush_storage()
    await db.close()
    log.info("Shutdown complete.")


# ── FastAPI app ──────────────────────────────────────────────

APP_DESCRIPTION = """
Orbit is a local-first trading **decision-support** backend.

⚠️ **Safety:** Orbit is decision support, not an autonomous trading bot. It never
places or executes orders on its own — every broker action requires explicit
human confirmation. All broker and persistence access flows through this
backend. Machine-readable policy: `GET /.well-known/agent.json`.

**Modules**
- **Orbit** — Ideas, Plans, Live, Review, Settings, and read-only agent market tools.

Use `conid` across module boundaries; ticker text is display metadata only.
Agent briefing: see `llms.txt` in the repository root.
"""

app = FastAPI(
    title="Orbit",
    version=APP_VERSION,
    summary="Local-first trading decision-support backend. Never trades autonomously.",
    description=APP_DESCRIPTION,
    contact={"name": "Orbit", "url": "https://github.com/BenArojas/orbit"},
    license_info={"name": "See repository LICENSE"},
    openapi_tags=[
        {
            "name": "agent",
            "description": "Discovery + capability/safety manifest for agents connecting to the backend.",
        }
    ],
    lifespan=lifespan,
)

app.state.session_secret = launch_secret()
app.add_middleware(SidecarSecurityMiddleware, secret=app.state.session_secret)


@app.get("/session/status", include_in_schema=False)
async def session_status():
    """Authenticated readiness check; never returns credentials."""
    return {"authenticated": True, "paper_only": True}


# ── CORS ─────────────────────────────────────────────────────

# Allow all three origins so the same binary works in dev (localhost:1420 or
# 127.0.0.1:1420) and in the packaged Tauri app (tauri://localhost).
# Using a set to dedup in case FRONTEND_ORIGIN is already one of the aliases.
_cors_origins = list({
    FRONTEND_ORIGIN, TAURI_ORIGIN, "http://localhost:1420", "http://127.0.0.1:1420",
    "http://tauri.localhost", "https://tauri.localhost",
})

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Request-logging middleware (Phase 8 / Task 4.2) ──────────
# Default on in dev (BACKEND_PORT == 8000), off in packaged builds.
# Override with PARALLAX_REQUEST_LOG=1 or =0.

if REQUEST_LOG_ENABLED:
    from request_logging import RequestLoggingMiddleware
    app.add_middleware(RequestLoggingMiddleware)
    log.info("Request logging enabled → backend/logs/requests.log")
else:
    log.debug("Request logging disabled (PARALLAX_REQUEST_LOG=0 or packaged build)")


# ── Exception handlers ───────────────────────────────────────
# These turn our typed exceptions into proper HTTP responses.


@app.exception_handler(IBKRAuthError)
async def ibkr_auth_error_handler(request: Request, exc: IBKRAuthError):
    return JSONResponse(
        status_code=401,
        content={
            "error": "ibkr_auth_error",
            "message": exc.message,
        },
    )


@app.exception_handler(IBKRConnectionError)
async def ibkr_connection_error_handler(request: Request, exc: IBKRConnectionError):
    return JSONResponse(
        status_code=502,
        content={
            "error": "ibkr_connection_error",
            "message": exc.message,
        },
    )


@app.exception_handler(IBKRRateLimitError)
async def ibkr_rate_limit_error_handler(request: Request, exc: IBKRRateLimitError):
    headers = {}
    if exc.retry_after:
        headers["Retry-After"] = str(exc.retry_after)
    return JSONResponse(
        status_code=429,
        content={
            "error": "rate_limit_exceeded",
            "message": exc.message,
            "endpoint": exc.endpoint,
            "retry_after": exc.retry_after,
        },
        headers=headers,
    )


@app.exception_handler(IBKRRequestError)
async def ibkr_request_error_handler(request: Request, exc: IBKRRequestError):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": "ibkr_request_error",
            "message": exc.message,
        },
    )


@app.exception_handler(ScreenerError)
async def screener_error_handler(request: Request, exc: ScreenerError):
    return JSONResponse(
        status_code=422,
        content={
            "error": "screener_error",
            "message": exc.message,
        },
    )


@app.exception_handler(GatewayError)
async def gateway_error_handler(request: Request, exc: GatewayError):
    return JSONResponse(
        status_code=502,
        content={
            "error": "gateway_error",
            "message": exc.message,
        },
    )


@app.exception_handler(ParallaxError)
async def parallax_error_handler(request: Request, exc: ParallaxError):
    """Catch-all for any ParallaxError subclass not handled above."""
    return JSONResponse(
        status_code=500,
        content={
            "error": "parallax_error",
            "message": exc.message,
        },
    )


# ── Routers ──────────────────────────────────────────────────

from routers.indicators import router as indicators_router
from routers.market import router as market_router
from routers.sectors import router as sectors_router
from routers.watchlist import router as watchlist_router
from routers.rs import router as rs_router
from routers.ws import router as ws_router

app.include_router(indicators_router)
app.include_router(market_router)
app.include_router(sectors_router)
app.include_router(watchlist_router)
app.include_router(rs_router)
app.include_router(ws_router)

from routers.triggers import router as triggers_router
from routers.fibonacci import router as fibonacci_router

app.include_router(triggers_router)
app.include_router(fibonacci_router)


from routers.watchlist_config import router as watchlist_config_router
app.include_router(watchlist_config_router)

# Phase 6.5 settings router — was authored but never registered here,
# so every `PUT /settings/{key}` from the frontend was silently 404-ing
# before Phase 8.9+. Fixed alongside the pulse-config work.
from routers.settings import router as settings_router
app.include_router(settings_router)

from routers.pulse_config import router as pulse_config_router
app.include_router(pulse_config_router)

from routers.health import router as health_router
app.include_router(health_router)

from routers.instruments import router as instruments_router
app.include_router(instruments_router)

from routers.drawings import router as drawings_router
app.include_router(drawings_router)


from routers.options import router as options_router
app.include_router(options_router)

from routers.market_scanner import router as market_scanner_router
from routers.catalysts import router as catalysts_router
from routers.portfolio_risk import router as portfolio_risk_router
app.include_router(market_scanner_router)
app.include_router(catalysts_router)
app.include_router(portfolio_risk_router)

from routers.agent import router as agent_router
app.include_router(agent_router)
from routers.agent_runtime import router as agent_runtime_router
app.include_router(agent_runtime_router)
from routers.agent_thesis import router as agent_thesis_router
app.include_router(agent_thesis_router)


from routers.tws_stream import router as tws_stream_router
app.include_router(tws_stream_router)
from routers.product_data import router as product_data_router
app.include_router(product_data_router)
from routers.plan_engine import router as plan_engine_router
app.include_router(plan_engine_router)
from routers.scenarios import router as scenarios_router
app.include_router(scenarios_router)
from routers.chart_plan_drafts import router as chart_plan_drafts_router
app.include_router(chart_plan_drafts_router)
from routers.review import router as review_router
app.include_router(review_router)

from routers.broker_connection import router as broker_router
app.include_router(broker_router)
from routers.themes import router as themes_router
app.include_router(themes_router)

# ── Health endpoint ──────────────────────────────────────────

@app.get("/health")
async def health(request: Request):
    """
    Health check — frontend calls this to verify the backend is alive.
    Also reports IBKR connection status so the UI can show appropriate state.
    """
    connected = request.app.state.tws_adapter.is_connected()
    return {
        "status": "ok" if connected else "degraded", "source": "tws",
        "ibkr_connected": connected, "ibkr_authenticated": connected,
        "ws_ready": connected, "gateway_running": connected,
        "gateway_state": "running" if connected else "error", "version": APP_VERSION,
    }
