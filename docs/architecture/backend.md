# Backend Architecture

This is the canonical guide for Orbit's Python sidecar. Code and executable
constants win when this document becomes stale.

## Boundary

- One FastAPI sidecar owns broker and SQLite access.
- React never calls IBKR or SQLite directly.
- Routers translate HTTP requests and typed errors; services own domain logic.
- Public and trust boundaries use Pydantic request/response models.
- `sidecar_security.py` authenticates every mutation, private read, and WebSocket.
  Only health/discovery/docs reads and CORS preflights are public. Rust creates
  a per-launch secret, passes it through private stdin, and never logs it.
- WebSockets carry the credential as an offered subprotocol, never a URL query.
- MCP is not mounted on the sidecar listener. It runs separately on authenticated
  loopback and exposes only a market quote tool. Provider requests are made by
  the sidecar with a Keychain key. Runtime sharing is off by default and never
  gives the model the sidecar or MCP credential.
- Errors distinguish authentication, network, rate limit, validation, and data
  failures. Do not add a bare `except Exception`.

## Data and Persistence

- Use Polars for dataframe work. pandas is allowed only through the pandas-ta
  bridge.
- `DatabaseService` owns SQLite access; routers do not issue raw SQL.
- Startup applies forward-only numbered migrations using
  `services/db_migrations.py`. Migration 1 adopts the legacy schema.
  Add a new migration for subsequent changes rather than editing the baseline.
- Before a file-backed database migration, SQLite's backup API captures committed
  WAL data into a mode-0600 file in `<database>.backups/`. A write reservation
  prevents intervening writers. The migration is rehearsed on a temporary copy
  with integrity and foreign-key checks, then applied in one transaction.
  Rehearsal or application failure rolls back the original and stops startup.
- `PRAGMA user_version` records the schema number; `schema_migrations` records UTC
  application times. A database from a newer app version is rejected.
  Restart at the current version does not create another backup.
- Recovery: stop Orbit and all database writers first. Restore a selected backup
  through SQLite's backup API into a **new** database file, verify
  `PRAGMA integrity_check`, and keep the original database and its WAL files
  untouched until recovery is confirmed. Never copy a backup over an open
  database or restore only the main file while leaving an old WAL alongside it.
- The service shares one SQLite connection across worker threads. Every access
  to that connection goes through `_run_read` or `_run_write`, which share one
  lock. Do not call `asyncio.to_thread` on the connection directly.
- `conid` is the instrument key. Display identity is owned by
  `InstrumentIdentityService`; symbol-to-conid lookup remains an IBKR concern.

## IBKR and Execution

- `TwsDataService` adapts product reads to `TwsBrokerAdapter`'s one `ib_async`
  connection. Market/indicator/sector/posture/RS reads, holdings, account reads,
  and options use TWS. `/data` exposes history coverage, contracts, raw holdings,
  day-trade rule status (D55), and the durable execution log.
- `get_product_data` is the transitional data dependency. Legacy test/reuse
  callers can still inject `IBKRService`, but production always selects TWS.
  The adapter never forwards a product request to Client Portal.
- `IBKRService` remains the Client Portal HTTP transport for retained
  explicit legacy lifecycle controls only. Startup no longer auto-starts its
  Gateway or tickle loop. Phase 8 retires it formally.
- Watchlists and optional alert-driven moves are now local SQLite operations.
  Settings exposes a repeatable paste-list import (D58): every symbol resolves
  to exactly one USD stock via TWS before any list is created (all-or-nothing),
  duplicate names conflict, and imports are capped at 20 lists / 200 symbols.
- Sector ETF mapping defaults to IBKR's classification; owner per-symbol
  overrides in settings win (D57) and metadata reports `sector_etf_source`.
- Quotes carry market-data type, UTC receipt time, age, freshness, and
  `entry_data_eligible`. Receipt time is not an exchange trade timestamp.
  Paper entry and place-override routes independently require a fresh live or
  streaming-delayed bid/ask with a visible feed label (D54); frozen, stale,
  future-dated, unknown, or invalid data is refused.
  The existing `/ws` interface is bridged to TWS streams with resubscription.
- TWS history uses regular hours and broker-native daily/weekly bars. Coverage
  reports the requested duration, returned span/count, and ATH as unknown until
  listing coverage is independently verified. RS is explicitly top-30-only.
- Migration 2 adds local watchlists; migration 3 adds executions and commissions.
  Broker events and reconnect `reqExecutions` snapshots upsert by execution ID.
  Commissions can arrive before or after executions. Unmatched records stay
  unmatched; Phase 2 supplies plan ownership and realized-loss calculations.
- Holdings include account/currency/security type and option contract fields.
  Unknown valuations/freshness remain unavailable, never zero-valued estimates.
  The legacy aggregate portfolio refuses missing valuations rather than
  inventing totals. Account performance curves and legacy scans are unavailable.
- `DayTradesRemaining` is exposed as raw broker evidence, not reinterpreted as a
  verified rolling-window count. Its freshness and paper boundary behavior remain
  unverified. No intraday authorization can be inferred from that read response.
- `ClientPortalExecutionAdapter` owns execution/account endpoint paths, verbs,
  and wire quirks for retained legacy callers only. TWS portfolio compatibility
  uses `TwsPortfolioReads`, which exposes no order mutations.
- Pacing constants live in `backend/constants/ibkr_pacing.py`; human guidance
  and cold-start troubleshooting live in `docs/ibkr-pacing.md`.
- Client Portal is retained only for legacy dependencies; its setup UI is
  unmounted and its old instructions are archived. Its order mutation routes are disabled. Legacy TWS live routes are also disabled.
- TWS mutations require a recognized paper port and exactly one connected
  account matching `DU`, an optional single letter, then digits (for example
  `DU123456` or `DUQ123456`). Orders explicitly name that account.
  The adapter rejects live mode even for an internal caller.
- Rust owns sidecar lifetime; the sidecar owns client ID 1. The webview cannot
  choose a broker client ID. Native stdin shutdown/EOF runs graceful cleanup.
- The approved phased replacement is
  `docs/design/2026-11-12-plan-agent/spec.md`; do not enable live trading early.

## Structure

- `backend/routers/`: HTTP and WebSocket boundaries.
- `backend/services/`: domain behavior and external adapters.
  `plan_errors.py` and `plan_values.py` hold shared engine errors and values;
  `plan_packaging.py`, `plan_ledger.py`, `plan_preflight.py`,
  `plan_order_status.py`, `plan_submission.py`, and `plan_guardrails.py`
  supply the stateless collaborators behind `PlanEngine`.
  `live_order_roles.py`, `live_trade_context.py`, `live_market_reads.py`,
  `live_trade_card.py`, `live_holdings_view.py`, and `live_snapshot.py`
  separate Live classification, reads, presentation, and snapshot assembly.
  `tws_errors.py` and `tws_field_values.py` supply broker leaf values;
  `tws_stream_hub.py`, `tws_market_reads.py`, and `tws_engine_orders.py`
  provide stateless broker collaborators. `tws_assistant_orders.py`
  quarantines the unchanged legacy Assistant methods until Phase 8.
  `TwsBrokerAdapter` remains the only owner of the `ib_async` connection,
  mutable broker state, event-handler closures, storage queue, and mutation gate.
- `backend/models/`: shared Pydantic contracts.
- `backend/exceptions.py`: typed error vocabulary.
- `backend/main.py`: sidecar lifecycle and dependency wiring.

## Commands

```bash
npm run tauri dev
cd backend
uv run python -m pytest tests/<focused-file>.py -q
uv run python ../scripts/check-sidecar-boundary.py
```

Standalone backend launchers are diagnostics only and do not give a webview an
authorized mutation credential. The smoke checker uses temporary data and does
not connect to IBKR or place orders.

Use `docs/testing.md` to decide whether a test is needed. Ruff and mypy are not
current project dependencies; do not claim they passed unless they are added and
actually run.

## Detailed Decisions

- `docs/superpowers/specs/2026-06-06-client-portal-execution-adapter-design.md`
- `docs/superpowers/specs/2026-06-06-instrument-identity-module-design.md`
- `docs/superpowers/specs/2026-06-06-trading-safety-module-design.md`

## Phase 2 plan engine

- `models/plan_engine.py`, `services/plan_engine.py`, and `routers/plan_engine.py`
  own the authenticated `/engine` draft/revision, preview, guardrail, analysis,
  and Compare contracts. Money uses Decimal and serializes as strings.
- `DatabaseService` composes `PlanStore` for migration-4 tables under its existing
  connection lock. Plans retain immutable revisions; changing the instrument
  requires a new plan. Order references bind a plan to one paper account.
- Reconciliation joins registered references to deduplicated executions and
  commissions. Unknown/mismatched evidence blocks new risk; unrelated executions
  remain unmatched; unaccounted current-day activity blocks new risk. Cooldown
  deadlines survive restart. Daily losses use the
  America/New_York trading date and fees once per execution.
- Entry preflight requests fresh observed buying-power fields with a bounded
  account-summary request and cancels that subscription afterward. Cached values
  with unknown freshness cannot satisfy it. A preview never sends an order.
- `services/plan_analysis.py` evaluates completed daily/native-weekly evidence,
  exposes warm-up counts, and leaves unavailable sources explicitly unknown.
  Opening-range news/earnings confirmation has no source and cannot pass.
- The Phase 2 API is not added to the read-only MCP router collection. No new
  agent order/session/guardrail tool is exposed. Submission remains a later
  human-controlled slice with fresh send-time validation.
- Paper graph evidence and unresolved acceptance checks:
  [`phase-2-progress.md`](../design/2026-11-12-plan-agent/phase-2-progress.md).

## Review account isolation

- Review reads, replay, ledger export, and end-of-day coaching are scoped to the
  active connected broker account. Paper and live plan bindings, executions,
  position changes, and journal writes never mix across accounts.
- Disconnected Review responses contain no prior-account trades or broker
  activity. The client asks the user to connect instead of exposing stale
  account data. Journal writes for a plan outside the active account fail closed.
- Broker status includes an opaque identifier for each connection. Review reloads
  when it changes, and the Agent Dock hides debriefs from the previous connection,
  including responses that arrive after a switch or disconnect.

## Phase 4 Ideas data

- `/engine/candidates` unions saved Fred leaders with Orbit-local watchlist
  membership. It returns source coverage/freshness without classifying missing
  published ranks as lagging.
- Playbook settings add per-playbook `postures`; old saved settings inherit
  the approved defaults. Saves use the existing settings table, without a DB
  migration. The same Python evaluator applies the posture and parameter edits.
- `/engine/chart/{conid}` accepts `1min`, `5min`, `15min`, `30min`, `1h`,
  `4h`, `1d`, `1w`, and `1m` (monthly). 9/21 EMA and 50/200 SMA use
  completed bars of the selected size. Earlier regular sessions warm up intraday
  averages. One- and five-minute charts show the current session, while 15-minute,
  30-minute, and hourly charts display recent sessions. Partial current hours and
  months are excluded. Insufficient history is reflected in the series coverage.
- Authenticated `GET /engine/chart/{conid}/stream?timeframe=…` pushes
  regular-session IBKR TRADES candles for intervals from one minute through daily.
  Each event identifies its instrument and interval. Repeated timestamps revise
  the forming candle, while rollover triggers completed-history refresh for
  indicators. The client cancels the subscription when the chart changes or closes.
  A closed-market status includes the next regular open. This is a display feed
  with no order effects.
- Compare includes normalized returns and aligns stock, market, available sector,
  and peers to common sessions. A missing sector mapping/history stays unavailable;
  it does not become a market proxy. These endpoints never submit broker orders.
- Exact US USD stock lookups (`get_conid`) qualify directly via
  `reqContractDetails` (and connection-scoped metadata cache) before falling back
  to `reqMatchingSymbols`. Completed daily, weekly, and monthly bar histories are
  cached per ET trading session inside `TwsHistoryCache` (cleared on disconnect;
  intraday bars are never cached), and endpoints that do not compute ATH skip
  `reqHeadTimeStamp`.

## Phase 5 drafting slice

- Chart-started stock drafts use authenticated `/engine/chart-drafts` routes.
  Unverified or incomplete drafts stay in SQLite outside the plan engine.
  An exact-revision save with verified broker metadata and valid plan fields
  promotes the draft and writes the engine revision in one transaction.
  Inline sizing shares the engine's Decimal arithmetic and has no order effects.

- `POST /engine/size` validates contract type, currency, multiplier, and broker
  tick size, then returns Python Decimal sizing and contract display identity.
  It does not require a current quote, register orders, or send to the broker.
  Contract-data failures return a visible 503; it does not invent a tick size.
- Stock-only pasted watchlists explicitly pass `sec_type="STK"` to resolution.
  An unrelated non-stock match that cannot be qualified is skipped during search
  qualification so it does not break a valid USD stock, and when multiple USD
  listings share a symbol (such as `SMH` on NASDAQ vs LSEETF), `get_conid`
  prefers a unique US primary exchange while still failing closed on true
  ambiguity. The all-or-nothing import rule is unchanged.
- Drafts include an optional `watching` flag (default false). It lives in the
  existing versioned JSON payload; no schema migration is required. Watch changes
  use the same accepted revision/conflict contract as other edits.
- `/engine/risk-preview` sizes up to three existing alternatives at a shared
  per-plan budget. `/engine/risk-revisions` requires explicit acceptance and
  exact revisions; all changes commit in one SQLite transaction or all roll
  back. No broker order registration or submission occurs. The normal single
  revision path shares the same atomic writer and instrument/submission checks.
- `/engine/plans/{id}/watch-status` reads contract-aware quotes and computes
  reference-minus-ask using Decimal. Near means below the trigger (or limit)
  within the configured chase allowance; past-limit is distinct. Frozen,
  stale, or unknown quotes return unavailable, never a fabricated distance.
  This read is not preflight or order authorization.
- Preview transport failures return a visible 503. Preview remains a snapshot,
  not permission to trade.

## Phase 5 submission and recovery

- `PlanEngine` delegates preflight, ledger reconciliation, order classification,
  submission, and armed-entry guardrails to the focused `plan_*` modules.
  Its public methods remain the caller and override boundary.
  Broker order bodies live in `tws_engine_orders.py`; their adapter delegates
  retain the original identity and mutation checks.

- `POST /engine/plans/{id}/submit` requires an exact accepted plan revision and
  reruns fresh send-time guardrails (paper port + single `DU` account identity,
  account binding, fresh D54 bid/ask quote, spread/chase/risk limits, fresh
  buying power, RTH calendar, daily realized loss, and persisted cooldown)
  before transmitting any order.
- `PlanStore.claim_engine_submission` persists durable SQLite submission claims
  and lifecycle events before broker transmission. Retries and post-interruption
  reconnects reconcile against broker open orders/executions by stable
  `orderRef` so duplicate orders are never submitted.
- `TwsBrokerAdapter.submit_engine_package` transmits parent-linked stock
  brackets without explicit `ocaGroup`/`ocaType` fields (staging parent and
  children with `transmit=False`, then transmitting the final child of that
  parent) and sets `outsideRth=False`. Supported options are restricted to long
  single-leg calls/puts with no attached brackets, automatic stops, or
  automatic take-profit orders.
- `POST /engine/plans/{id}/cancel-entry` calls
  `TwsBrokerAdapter.cancel_engine_order` and is classified as risk-reducing, so
  it remains available even while trading guardrails lock new risk.
- `GET /engine/plans/{id}/order-status` returns broker-reconciled status and
  truthfully surfaces `disconnected_at_broker`, `interrupted`, and
  `guardrail_canceled` states rather than fabricating live sync when Gateway is
  offline.
- `POST /engine/guardrails/check-armed` evaluates armed entries against current
  guardrails and cancels armed entries when a guardrail breach occurs.
- Phase 5 Scenarios 5–9 passed real IB Gateway paper-account acceptance on
  2026-11-24; terminal single-parent partial-fill cancellation remains
  `not_observed`. Live trading remains separately gated until Phase 10 approval.

## Phase 6 Live management

- `LiveTradeService` retains the action methods and per-plan locks.
  `live_snapshot.py` orchestrates snapshot reads through `live_trade_context.py`
  and `live_market_reads.py`; `live_trade_card.py` and `live_holdings_view.py`
  build the original ordered presentation payloads. These collaborators do not
  own broker state and receive the engine or adapter at runtime.

- `services/plan_live.py` (`LiveTradeService`) and `/engine/live/*` endpoints
  own the deterministic Phase 6 Live cockpit: `GET /engine/live`,
  `POST /engine/live/trades/{id}/{tighten,stop-to-entry,widen-preview,widen,fork,exit,cancel-remainder}`,
  `POST /engine/live/flatten-orbit`, `POST /engine/live/holdings/{conid}/{close,protect}`,
  and `POST /engine/live/working-orders/{order_id}/cancel`.
- Stop edits (`TwsBrokerAdapter.modify_engine_stop`) modify proven parent-linked
  `SELL STP` legs in place (same `orderId`, omitting explicit OCA fields on
  parent-linked children; standalone explicit-OCA orders are refused with
  `oca_group_modify_unsupported`). Tighten and stop-to-entry are risk-reducing
  (`reducing=True`, available while locked); widen is risk-adding
  (`reducing=False`), requires `confirmed_hold: true`, `expected_stop`, a reason
  of at least 8 characters saved to `engine_events`, and re-checks `max_risk`
  and all lock guardrails at send time.
- `POST /engine/live/flatten-orbit` enforces D45: it cancels only Orbit armed
  entries and exits only Orbit-managed open trades, leaving non-Orbit holdings
  and unmanaged working orders untouched.
- Non-Orbit working orders classify protective stops (`SELL STP`/`TRAIL` on a
  held long position) separately from entry orders: canceling an entry is
  risk-reducing (one click), while removing a protective stop requires
  `confirmed_hold: true` and passes risk-adding checks. `Protect it` places a
  GTC `SELL STP` for USD stocks only and refuses options.
- `GET /engine/live` remains readable while Gateway is disconnected, surfacing
  a truthful disconnected status, persisted events, and any unmatched broker
  executions or position changes in the inline catch-up payload without
  silently attaching external fills to an Orbit plan.

## Agent model readiness

- Review replies can select a single currently offered action. Vercel Luna
  receives an enum of the allowed choices. Orbit validates the choice again
  on click. The chart supplies alert levels and an explicit risk budget comes
  from the current user question. Only the user can save the resulting draft.

- New selections default to GPT-6 Luna. Unversioned saved selections with
  a null model keep GPT-4.1 Mini. Explicit models retain their permissions.
  Coaching stops before sending if the connection changes during key lookup.
- Vercel reviews pin Gemini 3.1 Flash Lite to Vertex and DeepSeek V4 Flash
  to Baseten. Orbit rejects unexpected routing, missing zero-retention
  confirmation and truncated replies without automatically retrying.
- `models/agent_runtime.py` defines `ModelReadiness` and immutable
  `CapabilityProfile` records keyed by `(provider, endpoint, model, task,
  schema_version)`. `services/agent_model_catalog.py` exposes pure
  `model_readiness(selection, catalog, as_of)`, `capability_profile`, and
  `supports_strict_json`.
- Published OpenAI API retirement dates are scoped strictly to direct OpenAI;
  OpenRouter and Vercel AI Gateway availability is evaluated independently.
- Catalog presence and `custom_tools` never establish strict JSON support;
  strict structured output requires an explicit verified capability profile.
- Authenticated `GET /agent/status` computes `readiness` locally without
  contacting any provider and never mutates stored settings or privacy resets.
  It also provides the direct retirement schedule and non-chat model prefixes
  used to check picker defaults, suggestions and typed model IDs.
- On an explicit catalog read, Orbit caches only model restrictions in memory
  for five minutes per provider. Key changes invalidate the provider cache.
  A superseded request cannot restore the old key's restrictions.
- PUT /agent/settings rejects a change to a known retired or incompatible model
  before persistence. An unchanged legacy connection can still edit privacy
  preferences. A missing catalog alone does not prohibit custom IDs.


## Agent Local RAG & Read-Only Review Analytics (Thread 2)

- **Local Hybrid RAG (`search_trading_memory`):** Runs a standalone LangGraph `retrieve → grade → cite` workflow (`LANGSMITH_TRACING=false`) against a dedicated sibling SQLite WAL index (`agent_rag.db`, FTS5 + `sqlite-vec` with automatic Polars `BLOB` cosine fallback). Syncing is lazy-automatic (no new mutation routes). Account IDs are stripped, raw USD figures are excluded unless `share_positions=True`, and `memory_level == 0` disables both external embeddings and memory search.
- **Safe Read-Only NL-to-SQL (`analyze_review_sql`):** Runs a standalone LangGraph `generate_sql → execute_sql → render_card` workflow (max 1 bounded retry) against a lazily materialized flat read-only snapshot (`agent_analytics.db`) exposing only `review_trades`, `review_debriefs`, and `review_playbooks`. Every query is enforced by a 4-layer read-only defense: (1) `sqlglot` AST single-`SELECT` + table/function allowlist + `LIMIT <= 200`, (2) SQLite `mode=ro` URI + `PRAGMA query_only = ON`, (3) `sqlite3.Connection.set_authorizer` allowing only `SQLITE_SELECT`, `SQLITE_READ` on the 3 allowlisted tables, and safe scalar/aggregate functions, and (4) `set_progress_handler` step/timeout abort + 200-row cap. `memory_level == 0` blocks execution, and USD columns remain `NULL` unless `share_positions=True`.

## Agent Parallel Specialist Investigation (Thread 3)

- **Parallel Specialist Graph (`run_specialist_investigation`):** Runs a standalone read-only LangGraph `StateGraph` (`LANGSMITH_TRACING=false`, zero new mutation routes) using `Send` parallel fan-out across up to four specialist workers (`playbooks`, `catalysts`, `portfolio_risk`, `memory`) converging at a `defer=True` `synthesize` join node. Live per-specialist `progress` pills and the unified `SpecialistInvestigationCard` stream over existing `POST /agent/turn/stream` via `get_stream_writer()`.
- **Privacy & safety boundaries:** Read-only only (never places orders or mutates local plans/alerts). `portfolio_risk` returns `severity="private"` with zero position details whenever `share_positions=False`, and `memory` returns `severity="private"` with zero RAG citations whenever `memory_level == 0`. Outbound `model_payload` strips details from any `privacy_gated` section before follow-up LLM narration.

### Themes Leadership Workspace (`/themes/*`)
- **Top-level `/themes` screen & local-first bar scoring:** `services/themes_service.py` scores 32 curated liquid themes (`constants/themes_catalog.py`, with `IBB` for Biotech and `DTCR` for Data Center & Networking) plus user-defined custom baskets (`custom_themes`), using a blended 20% 1M / 35% 3M / 25% 6M / 20% 1Y excess RS vs `SPY` gated by a rising-50-SMA health check (`domain/theme_scoring.py`).
- **IBKR pacing safety:** Reads locally cached daily bars from `DbHistoryStore` (`market_bars_daily`) first; `POST /themes/refresh` delta-fetches only missing session bars for benchmarks plus the Top 3 / selected theme / held positions through Orbit's existing TWS history cache.
- **SQLite migration #13 (`themes_workspace`):** Adds `custom_themes`, `theme_thresholds`, `theme_trim_events`, and `theme_weekly_snapshots`. All `/themes/*` mutation routes plus `POST /engine/live/holdings/{conid}/trim` require the desktop session secret (verified by `test_sidecar_boundary.py`). Past trims are counted automatically from real `broker_executions` (`SLD`/`SELL` fills deduplicated by order) and `engine_events` (`partial_trim`).
- **Read-only Agent MCP tools:** `mcp_server.py` and `routers/agent_runtime.py` expose read-only `themes_board`, `theme_detail`, and `theme_holds` tools (`readOnlyHint: True`, `openWorldHint: False`) backed by `MarketReads`.
