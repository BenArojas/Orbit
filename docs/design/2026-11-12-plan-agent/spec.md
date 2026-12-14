# Orbit plan agent: build spec

Status: approved by the user, including position sharing off by default; Phase 0 and Phase 1 complete and owner-approved (2026-11-13). Phase 2 acceptance remains open for the single-parent partial-fill test (see [evidence](phase-2-progress.md#open-acceptance-evidence)). The owner approved the Phase 3 implementation, native smoke check, and its two follow-up fixes on 2026-11-14. Both fixes now pass browser regression and packaged native verification; Phase 3 is complete. Phase 4 is implemented; on 2026-11-14 the owner authorized moving to Phase 5 with the verification gaps below carried forward. Phase 5 implementation and Scenarios 5–9 real IB Gateway paper-account acceptance **PASSED** on 2026-11-24 (see [paper-evidence/phase5-paper-2026-11-24.json](paper-evidence/phase5-paper-2026-11-24.json)). Phase 6 (Live) implementation is complete against fake-broker public API and browser workflows (Scenarios 11–16 & 20); real paper-account acceptance and owner Phase 6 approval remain open, and Phase 2 terminal `parent-partial` cancel remains open as `not_observed`. Updated 2026-11-24. Inputs: [brief](brief.md),
[scenarios](scenarios.md), [decisions](decision.md), and the approved [prototype](mockups/prototype/README.md).
The prototype is a behavioral and visual reference only. Its JavaScript math, simulated prices, scripted agent text,
and unverified broker order shapes are not production contracts.

## 1. Product and architecture

Orbit replaces Parallax, MoonMarket, and TWS Assistant with one flow: **Ideas → Plans → Live → Review**, plus Settings
and an agent docked on every screen. It is a local desktop application for one trader and one IBKR account.

```text
Tauri + React UI ── authenticated local HTTP/WS ── FastAPI sidecar ── ib_async ── TWS / IB Gateway
      │                                             │
      │                                    deterministic engine + SQLite
      │                                             │
      └── agent bridge ── API-key provider first   └── MCP: read-only tools
                          (Keychain)
                          Codex / Antigravity only after sandbox gate
```

- **The Python sidecar owns every actionable number.** It computes sizing, risk, prices, indicators, posture,
  playbook matches, Compare results, and guardrail decisions. The UI renders these values. The agent explains or
  proposes; it is never an authority for calculations.
- **One TWS/IB Gateway connection.** `services/tws_broker_adapter.py` becomes the only broker transport. Client Portal
  code and exclusive broker-session modes are removed only after the migration and Phase 1 exit checks pass.
- **One persistent plan model.** Plans, immutable plan revisions, order references, guardrail state, and the Orbit
  trade log live in versioned SQLite tables. No safety-critical state may exist only in process memory.
- **One operator.** The sidecar owns a fixed Orbit client ID and account binding. The UI cannot choose the broker
  client ID or use a request to switch the account.
- **Provider boundary.** Ship the API-key provider first, storing credentials in macOS Keychain. Codex and Antigravity
  plan sign-in remain unavailable until the OS-sandbox acceptance test in Phase 7 passes. Claude is API-key only.
- **Tauri boundary.** Audit the packaged app's v2 capabilities: grant only the UI and sidecar permissions the app needs;
  do not expose generic shell, filesystem, or network access to an agent process. Test the packaged app, not only Vite.
- **MCP boundary.** Keep MCP read-only. It may expose reads and a narrow allowlist of non-order UI intents; it never
  exposes order, broker-session, guardrail, or credential tools. Run over stdio or a separately authenticated local
  endpoint, not mounted on the general FastAPI listener.

## 2. Safety, identity, and authorization

| Boundary | Contract |
|---|---|
| Paper gate | Before live trading is separately approved, require both an approved paper port and a connected account ID with the `DU` paper prefix. A port by itself is not proof. Unknown, stale, mismatched, or non-paper identity blocks risk-adding actions. |
| Local API | Bind the sidecar to loopback. Tauri generates one unpredictable per-launch secret and gives it only to the trusted webview. Require it on every HTTP mutation and authenticate WebSockets before accepting subscriptions or commands. Never put it in a URL, logs, agent context, or persistent browser storage. |
| Legacy endpoints | Phase 0 disables the existing live-order routes and any route that can mutate broker orders outside the new paper-only gate. Deny by default; test the complete route inventory, not just the new router. |
| Risk classification | The backend classifies arm/place/widen/remove-stop as risk-adding. They re-check all guardrails immediately before send and fail closed. Exit, tighten, stop-to-entry, cancel-entry, cancel-unfilled remainder, cancel-armed-order, and the approved Flatten all scope remain available while locked. |
| Flatten all | Closes Orbit-managed trades and cancels Orbit-armed entry orders only. It does not liquidate other holdings or unmanaged orders. Those holdings are closed individually. |
| Human confirmation | Risk-adding controls require the 400 ms hold. Only trusted pointer/key events can start it. Synthetic events, agent actions, and keyboard events while typing are ignored. Any plan edit, price change, or revision change cancels the hold. |
| Plan mutation | Every accepted plan edit creates an immutable revision. A proposed change shows an old/new diff and requires the user's explicit acceptance. A submit names the revision it was prepared from; the backend rejects stale revisions and recalculates risk before sending. The agent cannot mutate a live order or directly accept a plan revision. |
| Broker identity | The sidecar selects a fixed client ID; requests from the UI cannot override it. Every Orbit order carries a stable `orderRef` derived from Orbit plan ID, revision, and leg role so reconnect reconciliation can identify it. |
| Stop changes | Do not assume an OCA child can be modified. Paper-test the actual order graph and stop-change operation first. Do not ship cancel-and-replace or same-ID modification unless the tested broker behavior preserves protection and avoids duplicate exits. If no safe operation is proven, keep stop-change controls disabled pending a new decision. |
| Agent | The agent cannot place, change, or cancel orders, edit guardrails, send keys, or access the session secret. It may draft plan-field suggestions only; a human reviews and accepts the revision. Order controls use `data-agent-hidden`; secrets use `data-agent-secret`; the UI bridge defaults to deny. |
| Agent process | API-key provider runs with only the Orbit tools required. Before enabling Codex or Antigravity plan CLIs, prove with OS-level tests that the child process cannot reach IBKR API ports, Orbit's sidecar, Orbit files, or other programs. A prompt or tool allowlist alone is not a sandbox. |
| Position sharing | A visible, persisted runtime setting controls whether positions/P&L are sent to the selected model; it must not be a build-time environment switch. Default is off (approved), disclose provider terms, and omit holdings when off. |

The sidecar must also reject expired/stale quotes, frozen or unknown market data, unhealthy Gateway state, and non-RTH
entry attempts. Read-only status and recovery actions remain available while trading is locked.

## 3. Persistent state and reconciliation

- Use forward-only, numbered SQLite migrations. Before applying a migration to the user's database, make a recoverable
  backup and verify the migration on a copy. Never use test cleanup that deletes app data or safety-anchor fixtures.
- Persist plans, revisions, guardrail settings, stop-out cooldown deadline, Orbit order references, executions,
  commissions, and plan events. Store timestamps in UTC and derive trading-day boundaries in `America/New_York`.
- On startup and every reconnect, reconcile `reqPositions`, open orders, executions (`reqExecutions`), and commission
  reports against the local log. Deduplicate executions by IBKR execution ID. Match orders by stable `orderRef` and
  broker IDs. Unknown fills or position changes are surfaced as unmatched; never silently attach them to an Orbit plan.
- The away/catch-up view reports events from the durable log and explicitly identifies changes made while Orbit was
  offline or not matched to its records. A restart must not reset plan state, cooldown, or order ownership.
- Preserve the existing database until validated migration and rollback checks pass. Port Orbit-local watchlists,
  alerts, drawings, and settings before removing their old backing services. Keep a temporary compatibility flag only
  for a bounded migration window; remove it after the new path is verified.

## 4. Data and engine contracts

### Data sources and truthfulness

| Need | Source and rule |
|---|---|
| Quotes/depth | TWS `reqMktData`; record market-data type and timestamp. Fresh streaming-delayed data is allowed with a label (D54); frozen, stale, and unknown quotes cannot authorize an order. |
| Bars | TWS `reqHistoricalData`; the current path has returned about 1 year of daily and 3 years of weekly bars. Test longer requests on representative symbols. Request indicator warm-up, at least 3× EMA length and full SMA length. Weekly EMA uses completed `1 week` bars, not resampled daily bars. |
| All-time high | Request sufficiently long history and compare with listing/history coverage. If coverage cannot be verified for a symbol, report ATH as unknown and disable ATH-specific conclusions; do not relabel a 1-year high as an ATH. |
| Positions/account | `reqPositions`, portfolio updates, `reqAccountSummary`, `reqPnL`/`reqPnLSingle`. Include account, currency, security type, multiplier, option strike/right/expiry, and market-data freshness. |
| Fills/P&L | `execDetailsEvent`, `commissionReportEvent`, and `reqExecutions` on reconnect. Daily loss uses the policy below, not an unverified UI estimate. |
| Contracts | `reqContractDetails` and `reqMatchingSymbols`; map industries/categories to sector ETFs. Explicitly include SMH for semiconductors and surface unknown mappings. |
| Options | `reqSecDefOptParams` and option `reqMktData` model Greeks. Verify market-data entitlements and non-null Greeks on the paper account; otherwise label unavailable and disable dependent screens/actions. |
| Relative strength | Port the existing Fred6725 source off Client Portal. Verify its actual coverage: the current implementation is top-30 only. Do not imply a full-universe ranking or classify an omitted symbol as lagging. Show coverage or hold the affected view until the source supports it. |
| Market posture | Port `market_assessment.py` to TWS bars and map outputs to the approved healthy/selective/defensive states. Do not expose the old `broad` state as though it were an approved posture. |
| Watchlists | Orbit-local after a one-time Client Portal import. Verify names, ordering, and alerts before retiring Client Portal; TWS watchlists are not the v1 editing source. |

### Deterministic rules

- **Stock sizing:** `shares = floor(risk_budget / (worst_allowed_entry - stop))`. For the approved IREN breakout example,
  trigger is `$18.85`, limit is `$18.90`, stop is `$18.05`; risk/share is `$0.85`, so a `$500` budget sizes to 588
  shares and `$499.80` planned price-to-stop risk. A stop can gap and fees/slippage can increase realized loss; never
  describe the estimate as guaranteed maximum loss.
- **Options sizing:** `contracts = floor(risk_budget / (premium × 100))`; return zero when one contract exceeds the
  budget. The premium paid is the defined maximum loss for a long option, before fees. Black-Scholes and Greeks are
  display estimates only, never sizing inputs.
- **Options order scope:** v1 permits only long single-leg calls/puts. It does not send attached option brackets,
  automatic option stops, or automatic take-profit orders. A displayed option target is an alert/reference only; the
  trader closes manually. No multi-leg orders, short options, or spreads.
- **Slip/chase:** for an entry whose fill price can float, recompute size when slippage consumes risk headroom. For a
  stop-limit breakout, size at the worst executable limit from the first draft and keep that quantity for fills at or
  below the limit; if the limit changes, recompute. Beyond the limit, block. Never increase size for a better fill.
- **Daily loss:** count realized net losses from trades closed during the current `America/New_York` trading day,
  including each commission once. Do not reserve open or armed risk. This is the user's accepted stacking risk: several
  open trades can lose their full planned risk before realized-loss lockout activates. Lock new risk-adding actions
  when the configured limit is reached; keep risk-reducing actions enabled.
- **Cooldown:** persist a stop-out cooldown deadline across process restarts. A restart cannot clear the cooldown.
- **Day-trade rule:** none. FINRA retired day-trade counting and the $25,000 PDT minimum effective 2026-06-04
  (Rule 4210 amendment, Notice 26-10), superseding the original PDT guardrail (D55). Intraday risk is governed by
  the other guardrails here and the broker's real-time intraday margin checks. Account reads report the rule
  status, and any legacy `DayTradesRemaining` tag, without gating on it.
- **Other guardrails:** max risk per trade, regular-hours calendar (ET, including holidays/DST), live-data freshness,
  spread, Gateway health, buying power, and no chasing. Check again at send time. Exits remain available.
- **Indicators:** EMA seeded by SMA, SMA, session VWAP, RSI 14, ATR, weekly EMA 8/9. Return `null` until warmed up and
  report `needs N bars, has M`; do not draw a partial indicator as complete.
- **Playbooks:** evaluate the five approved rule sets on completed daily/weekly bars. Every match reports each rule,
  pass/fail, measured value, and data coverage.
- **Compare:** report 1M/3M/6M/1Y returns, point difference, benchmark/sector/peer RS line and 50-day average, RS-line
  and price highs, verdict (in line under 2 points), and a flag. This describes historical data, not a prediction.

## 5. Broker order lifecycle

The present adapter is stock-only, and the package builder must not be treated as proof that IBKR accepts a proposed
parent/child graph. The prototype's MOC, GTD, target, and stop examples are illustrative until validated.

At the time of review, `tws_order_packages.py` accepts only MKT/LMT package parents and defaults legs to DAY, while the
breakout requires a stop-limit parent and swing protection may need GTC/GTD. Extend those constraints only after the
paper spike confirms each order type and TIF; do not silently send a different order than the plan describes.

Before Phase 2, run a bounded order-shape spike against the IBKR paper account. Record the exact orders, status
transitions, error codes, partial-fill behavior, and cancellation behavior for:

1. A breakout buy stop-limit parent with the `$18.90` limit and attached protective stop/targets.
2. Partial fills and cancellation of the unfilled remainder without losing protection on filled shares.
3. Target OCA quantities, fills, and remaining stop quantity.
4. Tighten, widen, stop-to-entry, and drag operations. In particular, test and document OCA modify error 10326.
5. DAY and GTD entry expiry, and prove an entry's expiry cannot cancel the protective stop for an already-filled position.
6. A time exit at 15:55 ET. MOC is not an acceptable substitute for “out by 3:55”; test a supported broker-side time
   condition or a connected-sidecar scheduled market order. If neither works with the expected outage behavior, disable
   the promise and return for a product decision rather than silently changing the semantics.
7. Disconnect/reconnect during pending, partial, and filled states; confirm no duplicate orders and correct recovery by
   `orderRef` and execution ID.

Do not enter Engine implementation until the paper spike produces a safe, reproducible stock order graph. If stop
modification cannot be made safely, do not substitute cancel-and-replace without proof that protection is never lost
and duplicate exits cannot occur. Keep the affected control disabled and raise the unresolved product decision.

For stock intraday time exits, never label an MOC as a 15:55 exit. For swing orders, entry expiry and position-protection
lifetime are separate: an unfilled entry may expire, but an open position's stop must remain valid. A GTC/GTD package
that removes the stop when the entry expires is not acceptable.

## 6. Testing and operational policy

- Use a deterministic fake broker at the public sidecar boundary for normal tests. It must model order status events,
  partial fills, reconnect snapshots, execution IDs, commission reports, paper/live identity, and relevant IBKR rejects.
  Use the real IBKR paper account only for the explicit order-shape spike and end-to-end paper acceptance.
- Test security at the API boundary: missing/wrong per-launch secret, rejected WebSocket before subscription, every
  disabled legacy mutation route, live port with `DU` prefix, paper port with non-`DU` account, stale identity, and
  allowed risk-reducing actions while locked.
- Use isolated temporary databases and versioned migrations. Test backups, restart persistence, and recovery; do not
  delete or weaken existing safety-anchor tests during cleanup.
- Prefer event-driven waits with bounded timeouts over fixed sleeps. Do not use 0.3-second sleeps as a proxy for a
  5-millisecond latency claim. Latency gates are measured separately against a fresh process in Phase 9.
- Run each scenario through its actual UI/API entry point and paper-data path. Important coverage includes repeated
  revisions, edits during a hold, partial fills, restarts, missed fills while Orbit is closed, stale quotes, and
  guarded exits.
- Follow [`docs/testing.md`](../../testing.md): protect each critical promise at its highest public boundary.

## 7. Phases and exit criteria

Each phase ends with its checks passing and the user's approval before the next phase. No live account is enabled before
Phase 10 approval.

| Phase | Goal | Exit criteria |
|---|---|---|
| 0. Groundwork and sidecar closure | Add repo `AGENTS.md` rules for money math and design records; remove README references to missing skills; inventory all routes and packaged Tauri capabilities; generate and pass a per-launch secret for every mutation and WebSocket; disable legacy live-order routes; enforce paper port **and** `DU` account prefix; move client ID ownership to the sidecar. | Backend tests prove unauthenticated/wrong-secret mutations and WebSockets fail, old live routes are disabled, paper identity is accepted, and either live-port or non-`DU` identity fails closed. Packaged-app capability review confirms the trusted webview is the only holder of its secret and no agent can invoke generic shell/file/network capabilities. |
| 1. One connection and transition | TWS/IB Gateway supplies current product data; port watchlists/alerts/settings, market posture, RS, and holdings; versioned DB migration with backup/rollback; retire Client Portal only after parity checks. | With Client Portal stopped: watchlist import and alerts survive restart; posture has the three approved states; the day-trade rule status is reported on paper (D55); frozen/stale/unknown data cannot authorize an order and delayed data is labeled (D54); bar/ATH coverage (D56), RS universe limits, SMH mapping, option fields/Greeks, executions, and commissions have documented pass/fail results. Unknown data is explicitly marked unavailable. |
| 2. Paper order-shape spike, then engine | First verify the stock package and stop-change semantics described above. Then implement persistent plan/revision state, sizing, guardrails, order package, indicators, playbooks, and Compare. | Paper evidence approves an exact order graph; fixtures match hand calculations including 588-share sizing; guardrail, restart, reconciliation, cooldown, and commission tests pass (D55 removes the old PDT gate). Unsupported broker behavior remains disabled, not simulated. |
| 3. UI foundation | UI SDK shell, approved theme, nav, dock, command palette, toasts, hold, shortcuts, agent bridge, and lazy loading. | Trusted-event and 400 ms hold behavior, revision invalidation, hidden controls, secret handling, and bridge refusal pass at the UI boundary. |
| 4. Ideas and charts | Market strip, playbook setups, Leaders, local watchlists, alerts, thesis, charts/drawings, Compare, and Playbooks. | Scenarios 1, 2, 4, and 18 work on TWS-derived data. Charts resize, zoom, and pan; labels never cover price action; text and controls do not overflow at 1024/1280/1440/1920px in both themes. Insufficient history and incomplete RS/sector data are visible and never fabricated. |
| 5. Plans and placing | Stock plan cards, risk slider, watch list, console, pre-arm, place, and slip handling. Options remain long single-leg, premium-risked, without automated brackets/targets. | Scenarios 5–9 work on the paper account with the proven order graph, exact revision, current quote, and all guards. Option UI does not imply an unshipped bracket. |
| 6. Live | Trade view, forks, one-click/keyboard actions, validated stop edits, partial fills, catch-up, holdings, and working orders. | Scenarios 11–16 pass, including interrupted/reconnected states and Orbit-only Flatten all scope. No unsupported stop edit is exposed. |
| 7. Agent | API-key adapter first, MCP read-only server, event check-ins, screenshot freshness, memory Level 0/1, Keychain, no-agent fallback, privacy copy. Add Codex/Antigravity only after the OS-sandbox test. | Scenarios 3, 10, and 19 pass; agent cannot reach broker/sidecar/files or issue order actions. Position sharing is controlled by the runtime setting. |
| 8. Review and cleanup | Review from the durable Orbit trade log; results by playbook; retire Client Portal, exclusive modes, obsolete pages, free-form ticket, and unused dependencies. Flex is not part of v1; older-trade import is a later feature. | Scenario 17 passes after restart/reconciliation; migration backup and rollback are verified; all retained data paths have a source and owner. |
| 9. Latency run | Measure and optimize UI action → sidecar, sidecar → `placeOrder`, and quote tick → screen against IB Gateway. Prefer streams over polling. | Report p50/p95/max from a fresh process on real supported paths, identify measurement conditions, and rerun after final optimization. Proposed budgets (under 10 ms, under 5 ms, under 100 ms respectively) are hypotheses to confirm, not reasons to weaken correctness or safety. |
| 10. Live trading | Only after paper results and separate explicit user approval, add a live-account gate and update `docs/architecture/modules.md` Trading Safety to match the implemented D14/D15 backend policy. | Live account is still rejected before approval; approval is an explicit backend setting/action and is covered by tests. |

Update `docs/architecture/modules.md` when the new safety behavior is implemented, not earlier than the code.

### Phase 3 native smoke evidence (2026-11-14)

The current checkout's sidecar and release `.app` were rebuilt. Native checks
used WKWebView with a separate smoke bundle identifier and a temporary SQLite
database; the original databases retained their pre-test SHA-256 fingerprints.
No broker was connected and only the labeled test actions were exercised.

Passed: all five screens, both theme renderings, persistent dock draft across
navigation, unavailable-agent operation, a rejected 120 ms pointer hold, an
accepted 650 ms pointer hold and keyboard hold, immediate Exit, Shift+E/Shift+F,
typing exclusions, toasts, palette filtering/navigation after focusing its input,
authenticated theme writes to the temporary database, and sidecar shutdown.
The earlier automated UI tests remain the evidence for the precise 399/400 ms
boundary, reduced motion, revision invalidation, and agent bridge restrictions.

Native follow-ups resolved and rechecked on 2026-11-14:

1. The palette now explicitly focuses the command input. Cmd+K → type → Enter
   navigates without a click in both the browser regression and native WKWebView.
2. Settings hydration now retries startup network failures through the shared
   query client, once per second for up to 120 retries; HTTP/auth errors and
   mutations are excluded. The shell stays usable while loading. The browser
   regression restores `light` after two failed reads, and the rebuilt native
   app restores its saved Concrete selection after a cold startup.

Validation after the fixes: `npm test` passed 191 tests; `npm run test:ui`,
`npm run build`, and the isolated native release build/check passed. Existing
tests were retained and the browser workflow was extended; no tests were removed.
The Phase 2 single-parent partial-fill evidence remains open independently.

### Phase 4 Ideas and charts evidence (2026-11-14)

Implemented on `feature/phase-4-ideas-charts` from `9dd18fb`. The owner subsequently
authorized the Phase 5 handoff with open verification gaps (see below).
Phase 5 has not begun; no broker orders were placed, modified, or
cancelled. All verification writes used temporary SQLite databases; no migration
was needed. Thesis remains an in-memory note until the later agent/plans phases.

| Journey | Fixture evidence | Gateway evidence and limits |
|---|---|---|
| 1. Morning look | Selective posture, qualifying setups, and the off-today group work through the public Python endpoints. | Successful run showed selective posture, 33 candidates, 6/11 sectors available, and no confirmed matches among the first ten evaluated names. Five missing sectors and top-30-only RS coverage remained explicit. RS came from an isolated copy of the saved Fred snapshot, not a fresh source fetch. |
| 2. Is it diverging? | Leading/lagging verdicts, peers, sector benchmark, common starts, and insufficient aligned history pass. | NVDA lagged SPY by 24.70 points over 3M, 2026-08-13 to 2026-11-13. SMH resolution was unavailable; the SPY comparison stayed usable. A public API regression covers that exception. |
| 4. Chart work | Resize, zoom, pan, drawing persistence and failed saves, daily/weekly warm-up, and an empty intraday session pass. Final indicator/drawing labels stay outside price action, with drawing levels available below the chart. | Successful run rendered 752 completed NVDA daily bars and 157 native weekly bars, saved a local level, and zoomed. Short-history and empty-session edge cases used fixtures. Final external-label polish was rechecked with fixtures; the fresh Gateway rerun was blocked at connection startup. |
| 18. Tune a playbook | RS 90 → 85 changes qualification; enabling Breakout in selective markets changes the posture gate. Settings survive reopening the temporary DB. | The RS threshold of 85 reached the real evaluator. NVDA's unpublished RS stayed unknown and did not become a fabricated match. |

- Final checks passed: `npm test` (191), `backend/.venv/bin/python -m pytest
  backend/tests -q` (501), `npm run build`, `npm run typecheck`, `npm run test:ui`
  (both the foundation safety journey and Ideas journey), and `npm run
  check:policy-drift`.
- Concrete and Warm Graphite at 1024/1280/1440/1920px passed overflow checks
  across all six Ideas views, plus chart/Compare layout checks and screenshots.
  The earlier successful `ORBIT_IDEAS_GATEWAY=1 npm run test:ui --
  src/orbit/foundation/ideas/Ideas.browser.spec.ts` run also captured both chart
  and Compare at the eight theme/width combinations.
- Remaining verification: the final Gateway cold-start rerun could not make
  its data server ready. A separate production-adapter read connection timed out
  after 20 seconds. The owner should restore Gateway responsiveness and rerun
  the opt-in check before accepting the phase. Test shutdown is bounded and
  leaves no test client attached. Packaged WKWebView smoke and real alert firing
  were not rerun. Local alert creation, local-list import, notes across navigation,
  and saved playbook behavior were checked in the browser workflow.
- Evidence artifacts for this session are in
  `/private/tmp/orbit-phase4-evidence/` (screenshots and `gateway-responses.json`).
  The Phase 2 single-parent partial-fill experiment remains separate and open.

#### Gateway rerun after owner re-login

The opt-in Ideas browser journey failed after approximately 2.5 minutes
(`gateway-rerun.log`, exit 1). Startup succeeded and the UI displayed selective
posture, 6/11 sectors available, and IWM unavailable. Importing NVDA into the
temporary watchlist displayed `Unresolved: NVDA`; the test then timed out after
120 seconds waiting for `Chart NVDA`. The underlying resolution failure has
not been diagnosed. Chart, Compare, theme/width, and playbook checks were not
reached in this run, so Phase 4 acceptance remains pending.

The preceding probe returned two SPY daily bars, but also reported a positions
timeout; an earlier probe reported IBKR connectivity error 1100. This is not
evidence of a fully healthy Gateway connection. The failed journey did not reach
its final response-export or no-order assertion; `gateway-responses.json` and
later-stage screenshots remain evidence from the earlier run, not this rerun.
Failure context is in
`/private/tmp/orbit-phase3-browser/ideas-Ideas.browser-Ideas--1be2c--edits-and-no-broker-orders/error-context.md`.

#### Owner-approved Phase 5 handoff (2026-11-14)

After the failed rerun, the owner authorized wrapping up Phase 4 and starting
Phase 5. This is permission to proceed with implementation, not evidence that
all Phase 4 exit checks passed. The failed run and earlier evidence above remain
unchanged.

Carry forward:

- Diagnose `Unresolved: NVDA` and repeat the Gateway journey. Closed markets can
  explain frozen quotes or absent current-session bars, but do not normally
  prevent contract resolution or historical reads; the root cause is unknown.
- Packaged Phase 4 WKWebView smoke and actual alert firing remain unchecked.
- Phase 2 single-parent partial-fill protection evidence remains open. Phase 5
  must not treat unverified order behavior as proven or enable unsupported paths.

Start Phase 5 with stock plan drafting, immutable revisions, backend sizing,
and guarded human-only pre-arm/place controls, using the existing fake-broker
public workflows for verification. Preserve the current quote, paper identity,
RTH, Gateway-health, revision, and hold gates. Actual paper-order experiments
require explicit authorization; live trading remains separately gated at Phase 10.
Phase 5 acceptance must cover scenarios 5–9 against the proven order graph.

### Phase 5 first slice (2026-11-15)

Implemented durable stock/long-option drafts, per-draft Python risk sizing,
explicit old/new revision acceptance, a persistent watched-plans list, and a
manual preflight console with quote quality and readable guard blocks.
The $500 / ($18.90 - $18.05) UI example yields 588 shares / $499.80.
Watching sends nothing and does not yet provide proximity notifications.
No broker orders were placed, changed, or cancelled.

Validation: 14 focused engine tests, the Plans browser journey, the foundation
trusted-hold browser journey, and the agent-bridge test passed. Typecheck and
production build passed. The browser journey covers both themes at
1024/1280/1440/1920px, failed saves, failed preflight refreshes, stale revision
refusal, and persisted watch state. Initial TypeScript issues were corrected.
The first policy-drift check required canonical architecture updates, supplied
with this slice. Full suites, packaged smoke, and real Gateway/order acceptance
were not run.

Still required before completing Phase 5:

- Resolve the Phase 2 single-parent partial-fill evidence before enabling the
  corresponding real order graph. Arm/place remains visibly disabled, with no
  submission endpoint. Send-time guards, idempotent submission/recovery, armed
  guardrail cancellation, and disconnected-order status remain to implement.
- Shared risk sizing and watch proximity feedback were subsequently implemented
  in the Sunday continuation below; real-data acceptance remains open.
- Option selection UX was subsequently implemented in the Sunday continuation;
  the supported option submission path still needs implementation/verification
  without implying automated exits.
- Complete scenarios 5–9 on paper after explicit experiment authorization.
  Phase 4 native/alert acceptance gaps remain open; the NVDA import fix and
  successful Sunday Gateway rerun are recorded below.

### Sunday continuation (2026-11-15)

The owner authorized continued work where broker capabilities permit, with
untested gaps listed for Monday. No actual paper orders were authorized or sent.

Implemented shared Python risk sizing for up to three saved alternatives,
explicit budget-diff review, and atomic immutable revisions (all accepted
or none). A concurrent edit during contract reads cannot partially update the
set. Intraday/Swing/Options alternatives receive a full budget each, not a split.
Watched cards now report read-only entry proximity every 15 seconds while this
screen is visible. Missing/frozen/stale quotes stay unavailable, failed refreshes
hide prior results, and snapshot time/type/RTH limitations are explicit.

The Sunday production-path read probe confirmed one paper account, NVDA and SPY
resolution, five daily bars for each, and fresh buying-power data. Its initial
10-second quote deadline expired for both symbols. The adapter's full fallback
can take 15 seconds, so that first probe alone does not establish quote failure
over its full supported window. With the full 20-second deadline, both quote
reads completed but had unknown type/freshness and were ineligible for entries.

Focused validation passed: 15 backend tests, the Plans browser workflow, the
existing trusted-hold browser workflow, typecheck, and production build.
The first validation attempt exposed a test-import error and duplicate React
sibling keys; both were corrected and the second attempt passed.
Remaining acceptance is tracked in [Monday checklist](monday-acceptance.md).

Subsequent Sunday work reproduced the import failure: `get_conid("NVDA")`
returned IBKRRequestError 422, while `get_conid("NVDA", sec_type="STK")`
resolved to 4815747 on the same connection. The stock-only paste import now
requests only stocks, avoiding qualification of irrelevant non-stock matches.
The existing public Phase 1 workflow covers an unresolvable non-stock match
without weakening all-or-nothing stock resolution.

The repaired opt-in Gateway journey **passed** in 58.8 seconds: local NVDA
import, 752 completed daily chart bars, drawing save/zoom, Compare, playbook
evaluation, both themes at four widths, the final no-order assertion, and no
page errors. The run refreshed `gateway-responses.json` and screenshots in
`/private/tmp/orbit-phase4-evidence/`; its log is
`gateway-sunday-stock-import.log`. This used the built Ideas sources before the
later Plans-only option-picker addition, not a packaged native build.

The option picker now selects underlying/expiry/strike/call-or-put through the
existing read-only options API; owner-entered premium limits are sized by
Python. Changing a selection clears the previous contract and invalidates
sizing/review. A fake-broker browser journey exercises both call and put
selection, premium-risk sizing, and shared risk across all three alternatives.
Real option-chain/quote/Greeks acceptance remains open.

Final focused backend gate: 24 tests passed (Phase 1 data/import, engine, and
atomic/watch workflows). The final typecheck, build, Plans browser workflow,
and trusted-hold browser workflow passed. No real broker order mutation was
introduced. Full suites and packaged native/alert checks remain deferred.

### Phase 5 submission and RTH evidence (2026-11-23)

Implemented Phase 5 paper submission, recovery, and armed-order lifecycle across
backend and UI, verified against fake-broker public API and Playwright browser
tests:

- **Backend submission & recovery:** added `POST /engine/plans/{id}/submit`,
  `POST /engine/plans/{id}/cancel-entry`, `GET /engine/plans/{id}/order-status`,
  and `POST /engine/guardrails/check-armed`; implemented
  `TwsBrokerAdapter.submit_engine_package` (parent-linked stock brackets without
  explicit OCA, single-leg long options only with no brackets/auto-exits,
  `outsideRth=False`) and `TwsBrokerAdapter.cancel_engine_order`; persisted
  durable SQLite submission claims/events in `PlanStore` for revision-specific
  idempotency, fresh send-time guardrails, interruption/reconnect recovery with
  zero duplicate orders, armed-order guardrail auto-cancellation, and truthful
  disconnected order status.
- **UI wiring:** added `OrderStatus.tsx`, wired the trusted 400 ms
  `RiskAddingButton` hold to revision-specific submission (invalidating on
  revision, preflight, or quote changes), wired one-click `RiskReducingButton`
  to armed-entry cancellation (available even while locked), surfaced truthful
  `disconnected_at_broker`/`interrupted`/`guardrail_canceled` states, and kept
  long single-leg options explicitly manual-exit without brackets.

**2026-11-23 RTH paper-account evidence (sanitized; no account IDs recorded):**

- **Passed:** `check-paper-data.py` and `check-phase1-paper.py` observed `live`,
  `fresh`, `entry_data_eligible: true` quotes on SPY/QQQ/NVDA/IREN, `fresh`
  buying power, `option_greeks: {status: "observed", market_data_type: "live"}`
  on NVDA, and verified IREN 10y ATH (`76.87`) with SPY/QQQ/NVDA `partial` and
  RS top-30-only gaps preserved. `check-phase2-engine.py` (`15:53:52 ET`,
  `order_calls: 0`) returned `eligible: true`, `quantity: 5`, `blocks: []`,
  750 daily / 156 weekly bars, 10/11 indicators, and 1M/3M/6M/1Y SPY/QQQ
  Compare. Real NVDA stock/option drafting, shared risk across 3 alternatives,
  atomic revisions, SQLite reload, and option contract resolution (`20261224`
  140 C `942241638` & P `942243717`, multiplier 100, tick `0.01`, 4 contracts /
  $2,000 full premium risk) passed on a temporary DB with 0 orders. Gateway
  disconnect/recovery failed closed (`IBKRConnectionError`,
  `TwsPlaceOrderGuardError: not_connected`, reconnect `unavailable` with no
  stale success).
- **Not observed / open:** Phase 2 `parent-partial` (`O2-ceec429305`, 15:53:25
  ET) saw transient `[80.0, 80.0, 80.0]` partial fills then filled all `101.0`
  shares before cancel arrived (`parent_partial_fill: not_observed`, **NOT a
  pass**; `parent_fill_protection: pass` at `101.0`; cleanup verified `0`
  shares / `0` open orders). Live watch-price proximity transitions, eligible
  vs chase preflight on a non-held symbol, Step 5 option Greeks, and
  `ScannerService` RTH price-alert firing were blocked by IBKR Error 10197
  (competing live session ~15:56 ET) and the 16:00 close (NVDA was also held in
  the paper account). Packaged WKWebView Phase 4/5 smoke and Phase 5 Scenarios
  5–9 real paper-account acceptance remain open; live trading remains prohibited
  until Phase 10 approval.

### Phase 4/5 RTH & packaged WKWebView verification (2026-11-24)

- **Passed:**
  - **Phase 5 Scenarios 5–9 real IB Gateway paper-account acceptance PASSED**
    (`12:12:22–12:12:51 ET`, sanitized receipt:
    [paper-evidence/phase5-paper-2026-11-24.json](paper-evidence/phase5-paper-2026-11-24.json),
    ready for owner Phase 5 approval / Phase 6 start): single `DU` paper account
    on port `4002`, default `$0.03` spread guard; Scenario 8 `chase_limit`
    refusal (`0` orders); Scenario 5/7 `SPY` 2-share `STP LMT` bracket arming +
    idempotent replay (`duplicate: true`, `0` extra orders, `3` open orders);
    Scenario 7/20 disconnect (`disconnected_at_broker`, cancel refused) →
    reconnect reconciled to `armed`; Scenario 9 tightened `max_risk` auto-cancel →
    `guardrail_canceled` (`0` open orders); Scenario 5/7 `SPY 20261208 760.0 C`
    single-leg `BUY LMT` 1 contract (`0` brackets) → `armed` → one-click
    `cancel_armed_entry` → `canceled`; cleanup verified `0` stock, `0` option,
    `0` open orders. (An earlier `11:31:45 ET` attempt had been blocked by IBKR
    Error `10197` with `0` orders.)
  - Isolated packaged macOS WKWebView and PyInstaller sidecar smoke
    (`com.orbit.desktop.smoke`, rebuilt sidecar and release `.app`, `401` auth
    lockdown, authenticated Phase 4/5 routes, fail-closed `409` offline submit,
    legacy `403`, clean launch/quit with 0 orphans, and unchanged SHA-256 on both
    real user databases).
  - Live RTH watch-price proximity (`waiting`, `near`, `at_entry`, `past_limit`)
    and eligible-vs-chase preflight on unheld `SPY` (`756733`, `11:28–11:29 ET`,
    `live` + `fresh` + `regular_hours: true`, 0 orders; transient `$0.04` spread
    vs `$0.03` default `max_spread` also confirmed the spread guard).
  - Live RTH `ScannerService` price-alert firing on `SPY` (`1D` fire rule
    triggered `1`, quiet rule stayed `0`, `1` persisted hit in a temporary
    SQLite DB).
- **Still open:** Phase 2 terminal `parent-partial` cancel remains
  `not_observed` (**NOT a pass**). Run `O2-5ebba97531` (`11:30:27 ET`) filled
  all 101 SPY shares instantaneously (`partial_quantities: []`,
  `parent_fill_protection: pass` at `101.0`, cleanup `0`/`0`). Adapted
  `12:13–12:14 ET` runs (`O2-d4f909d3b3`, `O2-94e7df8445`, `O2-9a1cbaf4bc`,
  `O2-3ad2be9684`) across `SPY` (`180` shares, unfilled/canceled), `IWM` (`500`
  shares, partials `440 -> 460 -> 500`), `DIA` (`180` shares, partials
  `80 -> 120 -> 180`), and `GLD` (`140` shares, partials `59 -> 140`) observed
  IBKR dynamically scaling child stop/target quantities on intermediate partial
  fills, but IBKR's paper matching engine finished tranches in 3–25 ms before
  `PendingCancel` landed (`code 10148`); cleanup left `0` shares / `0` open
  orders on every symbol. Sanitized receipts appended to
  [paper-evidence/phase2-orders.jsonl](paper-evidence/phase2-orders.jsonl).

### Phase 6 Live implementation (2026-11-24)

Implemented on `feature/phase-4-ideas-charts` after owner authorization to carry
forward from Phase 5:

- **Backend:** `backend/services/plan_live.py` (`LiveTradeService`),
  `/engine/live/*` routes in `backend/routers/plan_engine.py`, Pydantic models in
  `backend/models/plan_engine.py`, and proven parent-linked in-place stop
  modification, Orbit exit, stock holding protection, and working-order cancel
  methods in `backend/services/tws_broker_adapter.py`. Standalone explicit-OCA
  modification remains disabled (`oca_group_modify_unsupported`).
- **Frontend:** Replaced the `Live` placeholder with `src/orbit/foundation/screens/Live.tsx`
  and `src/orbit/foundation/live/` (`StopRail.tsx`, `WidenInline.tsx`,
  `TargetFork.tsx`, `CatchUpCard.tsx`, `HoldingsPanel.tsx`, `api.ts`, `live.css`).
  Retained `TestWorkspace` on `/foundation-test` so `PlanAgentShell.browser.spec.ts`
  keeps all Phase 3 trusted-hold assertions intact.
- **Validation (fake broker, temp SQLite DBs):** Full backend pytest suite
  (including `backend/tests/test_phase6_live.py` and `test_sidecar_boundary.py`),
  full frontend Vitest suite, `typecheck`, `build`, all 4 Playwright browser
  suites (including `Live.browser.spec.ts` covering Scenarios 11–16 & 20 across
  Concrete/Warm Graphite themes and 1024/1280/1440/1920px), `check:policy-drift`,
  and `check-sidecar-boundary.py`.
- **Audit & paper-gateway check (2026-11-24):** A light code/edge-case audit and
  real IB Gateway paper check (`12:47 ET`, port `4002`, temp DB) surfaced eight
  issues that were fixed before commit: per-plan locking and duplicate-exit
  idempotency in `LiveTradeService` plus disabled pending state on
  `RiskReducingButton`; one-shot timer/choice guard in `TargetFork.tsx`;
  `TwsDataService` wiring into `live_service` for real 3M SPY Compare; Eastern
  Time (`America/New_York`) option DTE calculation; persistent unmatched
  catch-up dismissal (`Got it`) that re-opens on new mismatches; contract
  `min_tick` snapping in `StopRail.tsx`; fresh-context stale-stop recheck in
  `widen_stop`; and requesting `TotalCashValue` / `NetLiquidation` in
  `entry_account_snapshot`. On the real paper Gateway, Check 1 (`live_snapshot`,
  6 baseline holdings, fresh buying power) passed, while order Checks 2–6 were
  blocked safely (`0` orders sent, `0` leftovers, all 6 pre-existing holdings
  untouched) because IBKR returned `market_data_type=unknown` on all five
  candidate stocks. Full real-paper Live mutation acceptance remains open.

### Phase 7 agent implementation

- API-key providers are OpenAI, OpenRouter, and Vercel AI Gateway on macOS.
  Orbit stores separate keys in Keychain and never returns them to the webview.
  Provider and model changes reset position sharing. No local model or plan CLI
  is launched. Codex and Antigravity remain gated on OS-level sandbox evidence.
- FastMCP uses a separate, authenticated loopback listener. It registers only
  `market_quote`. There is no MCP endpoint on the general sidecar listener,
  and the cloud model never receives a local session or MCP credential.
- The image reader transcribes chart evidence. Python checks the ticker,
  timestamp (at most one chart interval old), and price against a fresh live
  bid/ask. Image evidence never sets plan prices. Intraday opening-range,
  swing breakout, and long-call alternatives use IBKR data and engine sizing.
  Premarket data remains unavailable. Saving is an explicit, atomic draft-only
  operation; the ordinary Plans and Live safety controls are unchanged.
- Live check-ins derive from recorded fills and targets, a fresh quote near a
  stop, completed-bar volume, and an intraday checkpoint. They expire without
  broker actions. Asking the agent to explain is optional and explicit.
- Settings control Level 0/1 memory and default-off position sharing at runtime.
  [Privacy](../../privacy.md) explains what is sent and what stays local.
  See [Phase 7 acceptance](phase-7-acceptance.md) for the remaining owner checks.

Verification used a fake provider, fake broker, and isolated databases.
Scenarios 3, 10, and 19 passed at the API and browser boundaries, including
fresh, stale, and mismatched screenshot evidence, review and atomic save of
three drafts, refusal of an order tool call, runtime sharing off after opt-in,
and manual planning after quota failure. The check-in API also passed target
and fill deduplication and expiry, with no actions on expiry.

Final checks: 509 backend tests, 192 frontend unit tests, all five Playwright
workflows, typecheck, production build, and policy drift. An isolated native
Keychain item passed create, read, replace, and delete. The packaged WKWebView
started the authenticated sidecar and its listener closed on app exit. The
bundled sidecar also passed the Keychain availability, private defaults,
separate authenticated MCP bind, blocked order, and CLI-gate checks. No real
broker orders or OpenAI requests were sent. Real-provider and real-market
acceptance remain unverified.

### Phase 8 Review and cleanup

Review projects trade stories and playbook results from durable SQLite records and shows the exact Level 0/1 memory payload. Unmatched fills and unexplained position changes are displayed separately from Orbit trades. Migration 5 adds reconciliation records without dropping existing data.

Client Portal, broker mode switching, and the free-form ticket are retired. See the [Phase 8 ownership audit](phase-8-ownership.md) for retained data paths. Scenario 17 and migration recovery are exercised with an isolated database and fake broker. No Flex import or Phase 10 live-trading work is included.

### Consolidated real-paper RTH acceptance (2026-12-03)

Ran on IB Gateway Paper (port `4002`, single `DU` account, isolated temporary SQLite DB, baseline holdings verified unchanged before and after, source `backend/parallax.db` SHA-256 unchanged):

- **Post-Phase-9 features (read-only, `0` orders):** All 7 expanded chart timeframes (`1min`, `15min`, `1h`, `4h`, `1d`, `1w`, `1m`) on `SPY`, live NDJSON candle stream (`GET /engine/chart/756733/stream?timeframe=1min`), chart-side draft sizing and atomic promotion to a saved engine plan (`/engine/chart-drafts`), and intraday relative-strength Compare (`GET /engine/compare/4815747/snapshot?timeframe=1min` returning 70 aligned `1min` candles across `NVDA`, `SPY`, and `SMH` after fixing US-exchange disambiguation and unresolvable non-stock search candidates) **PASSED**.
- **Phase 6 Live (real paper orders):** 2-share `TLT` bracket filled cleanly (`open`, `protection_warning: null`); `tighten` (`79.19 -> 79.34`) and `widen-preview` + `widen` (`79.34 -> 79.24`) updated the parent-linked broker stop with zero duplicates; 2-share `IWM` resting breakout armed cleanly; `POST /engine/live/flatten-orbit` canceled `IWM`, market-exited `TLT` via its registered `:exit` `order_ref` so Orbit reconciled `TLT` to `status: "closed"` / `open_quantity: "0"`, and left all 6 pre-existing baseline holdings identically untouched (**PASSED**). `stop-to-entry` and `target1_fork` did not trigger naturally during the run (`not_observed`).
- **Phase 8 Review & full process restart:** After stopping Sidecar #1 and starting a fresh Sidecar #2 against the same SQLite DB and reconnecting to `4002`, `GET /engine/review` reconstructed the complete `TLT` chronological trade story (revision, submission, fills, deduplicated commissions, tighten, widen, exit, `planned_risk_usd: "1.60"`, `net_realized_usd: "-2.622706"`, `realized_r: "-1.63919125"`), matching `playbook` results (`orb`, 1 trade), empty `unmatched` with baseline holdings kept separate, and exact Level 1 -> Level 0 `/agent/status` memory parity (**PASSED**).
- **Phase 7 check-ins:** Repeat reads and post-restart reads returned zero duplicates/replays; initial fill check-in was missed due to missing reconciliation before check-in collection and sub-second IBKR execution clock skew (fixed and regression-tested; live market event check-ins remain `not_observed`).
### Phase 10 Live trading (2026-12-03, owner approved — D61)

- Enabled verified live-account trading on IB Gateway Live (`4001`) and TWS Live (`7496`) alongside paper (`4002`/`7497`), per owner approval (D61, direct port selection in Settings without an extra off-by-default toggle; clean `Live account` top bar when live-connected).
- Strict backend identity gate enforces single-account port+prefix parity (`4002`/`7497` + `DU…` for paper; `4001`/`7496` + `U…` for live), rejects all mismatched/multi-account/disconnected states, isolates plans by `account_hash` so paper plans cannot submit to live accounts, and applies full D14/D15 risk guards.
- Updated `docs/architecture/modules.md` Trading Safety to the implemented D14/D15 backend policy (D20) and added `backend/tests/test_phase10_live_gate.py`. All Phase 10 automated checks use fake brokers and temp SQLite DBs (zero real live orders placed). Human-operated Phase 9 submit-latency samples (`ORBIT_PHASE9_MANUAL=1`) remain optional on a clean paper day.

### Scenario planning

**2026-12-12 · Plans builder implemented.** [Scenario 21](scenarios.md#scenario-planning) starts with two
saved plans for a ticker selected through sector leadership and playbook evidence. The builder uses
the existing create and append APIs, plan revisions and local storage.

- **Entry.** Show **New scenario** in Plans even with zero trees. Explain how to save a compatible
  alternative when there are too few plans. Show the primary and one editable alternative together.
  Switch paths in place. Keep actively watched scenarios visible when selecting another saved scenario.
- **Defaults.** Suggest the symbol and primary label as the name. Preselect a sole compatible alternative.
  A stock breakout uses its trigger, otherwise use the limit. Reverse the comparison for shorts.
  Use an option's underlying trigger when available. Leave the price blank for an unanchored spread.
  Editing a condition never changes the saved plan.
- **Composition.** Select one saved primary and one to six distinct alternatives. Resolve the underlying
  from the stock contract, option anchor or spread. Explain missing identity and reject mismatches.
  Preview labels, revisions, conditions and per-plan risk. Save the tree in one request. **Add alternative**
  on an existing tree attaches one plan to the root. A failed save keeps the inputs.
- **Meaning.** Choose **At or above** or **At or below** for the underlying price. Conditions apply
  independently of fills. A stock primary is a reference plan. Existing parent-target logic uses option
  anchors and cannot infer a stock fill. Keep existing trees readable. Do not imply mutual exclusion,
  automatic cancellation or a shared loss cap.
- **Monitoring.** Distinguish saved, watching and unavailable states. Show delayed data explicitly.
  Suppress readiness for an unknown, stale, frozen or untimestamped quote, a changed plan revision,
  or an obsolete response. Revisions follow the saved plan. A change requires a fresh status check.
  Keep preflight, the human hold, broker checks and order submission unchanged.
- **Agent follow-up, outside this build.** Evaluate the setup using sector leadership, playbook evidence and invalidation conditions.
  Show missing evidence. Keep this assessment independent of personal trade history and positions.
  The existing optional critique can use personal context. Leave it unchanged and review the separate
  evidence-only request before wiring it into the builder.

**Verification, 2026-12-12.** Five backend and nine frontend scenario tests passed. With a simulated broker
and temporary SQLite, the routes saved a tree, surfaced the alternative at $96, cleared it at $97,
appended a branch and retained the plans after deletion. No order references were created. An isolated
Chromium check with simulated data covered creation and append, with layout checks at 460, 730 and 1050 px.
Packaged desktop and connected IBKR acceptance remain open.

#### Plans builder implementation

| File | Responsibility and public contract |
|---|---|
| `src/types/scenarios.ts` | Define `ScenarioDraft { name: string, primaryPlanId: string, primaryLabel: string, alternatives: ScenarioAlternative[] }`, `ScenarioAlternative { planId: string, label: string, price: string, condition: "above" \| "below" }` and `ScenarioBuilderProps { plans: Plan[], tree?: ScenarioTreeRecord, onClose(savedId?: string): void }`. Mirror the status fields below, using ISO timestamps. |
| `src/orbit/foundation/plans/domain/scenarioBuilder.ts` | Match compatible plans and prepare existing requests. `buildScenario(draft: ScenarioDraft, plans: readonly Plan[], symbol: string): Required<ScenarioTreeCreate>` and `buildAlternative(input: ScenarioAlternative): ScenarioBranchCreate`. |
| `src/orbit/foundation/plans/plans.css` | Style the compact branch preview and saved paths with existing theme tokens, container queries and reduced-motion support. |
| `src/orbit/foundation/plans/components/ScenarioBuilder.tsx` | Inline form and preview. `ScenarioBuilder({ plans, tree, onClose }: ScenarioBuilderProps): React.ReactElement`. Reuse existing sizing for the selected stock's symbol and existing scenario hooks for writes. |
| `src/orbit/foundation/plans/ScenarioTreePanel.tsx` | Entry, empty state, branch actions and current status. Retain `ScenarioTreePanel({ plans }: { plans: Plan[] })`. |
| `src/orbit/foundation/plans/useScenarioTrees.ts` | Discard stale snapshots and late stream responses. Preserve `useScenarioTrees()` and `useScenarioTreeWatch(treeId: string, active: boolean)`. |
| `backend/models/scenarios.py` | Add `plan_revision: int` to scenario node status and `market_data_type: str`, `valid_until: datetime \| None` to tree status. Keep stored records unchanged. |
| `backend/services/scenario_trees.py` | Validate identity and branch inputs in `create(req: ScenarioTreeCreate) -> dict` and `add_branch(tree_id: str, branch: ScenarioBranchCreate) -> dict`. Bind `status(tree_id: str) -> ScenarioTreeLiveStatus` to the evaluated revision and quote. Reuse HTTP routes. |
| `backend/tests/test_scenario_trees.py` and `src/orbit/foundation/plans/ScenarioTreePanel.test.tsx` | Cover first save, append, invalid inputs, restart, delayed and stale data, revision changes, explicit confirmation and zero automatic orders. |

### Options trade management

**2026-12-12 · Live options.** See [position identity, value and exceptions](scenarios.md#options-trade-management).
Live checks contract ownership again on the server before acting. The stock workflow and manual order
controls remain in place. The dedicated spread exit ticket is restricted to verified paper accounts.
Manage live-account spreads in IBKR.

**Original failure.** In an isolated broker fixture, one vertical spread produced different Live results
depending on how its executions arrived. The ledger reported one open spread throughout.

| Recorded fills | Live before the fix | Mock exit observed |
|---|---|---|
| Long and short legs | Closed, both holdings listed as external | Holdings Close sent only the long leg |
| Combined fill | One open, priced from the long leg | Exit now and Flatten each sent only the long leg |
| Combined fill plus both legs | Average debit 5.50 instead of 4.00 | Exit now sent only the long leg |

The fixture used a temporary database and a mock IBKR client. No broker session was opened.
A separate single-leg check showed a two-hour-old last price as current and used yesterday's close
when no current price existed. These cases drive the Live regression checks.

#### A. Prevent one-leg spread exits

- Bind submitted combo references to the current verified account and both contract IDs. Check broker
  positions, signed quantities, executions and open orders. A shared contract, missing leg, conflicting
  account or ambiguous ownership blocks the affected option exit. Never infer a pair from symbols alone.
- Recheck at the service boundary before registration, cancellation or submission. A spread must never
  reach the generic single-contract exit, including through a plan, a holding, a shortcut or bulk flatten.
  Direct requests return a conflict with a reason. Keep independently verified stock and single-leg exits.
- Flatten reports submitted exits, canceled entries and skipped positions separately. Check membership
  even for spreads that Live labels closed. Deduplicate skipped positions. Keep intentional cancellation
  of an unfilled entry distinct from closing an open spread.

The guard uses submitted references. A saved preview alone cannot reserve a contract. Unresolved
combination orders and unassigned opposing option positions can also block Holdings Close. The broker
snapshot may omit combination details, so verify ambiguous positions in IBKR. Tests use simulated
orders and temporary databases. Paper Gateway and live order behavior remain unverified.

| Exit guard | Responsibility and public contract |
|---|---|
| `backend/models/live_options.py` | `OptionExitScope` carries verified account identity and per-contract ownership. `SkippedExit` carries plan ID, symbol and reason. |
| `backend/services/live_options.py` | `async load_exit_scope(engine: PlanEngine) -> OptionExitScope`. Read current bindings, fills and broker state. |
| `backend/domain/option_exit.py` | `exit_block(scope: OptionExitScope, conid: int, plan_id: str \| None) -> str \| None`. Reject a spread plan or claimed leg even when Live reports it closed. |
| `backend/services/plan_live.py` | Enforce the check inside existing `exit_trade`, `close_holding` and `flatten_orbit`. Extend the flatten result with `skipped_exits`. |
| `backend/services/live_snapshot.py` | Set `can_exit` and an optional `exit_block_reason` for affected cards and holdings. Never authorize from a cached snapshot. |
| `src/orbit/foundation/live/api.ts` | Extend `LiveOrbitTrade` and `LiveHolding` with the block reason. Include `option_spread` in the instrument union and skipped exits in the response. |
| `src/orbit/foundation/live/HoldingsTable.tsx`, `OrbitTradeCard.tsx` and `useLiveActions.ts` | Show the block reason instead of a close button, suppress misleading stock controls on spreads and report partial completion accurately. Shortcuts retain the same guarded endpoints. |
| `backend/tests/test_live_options.py` and `src/orbit/foundation/live/LiveOptions.test.tsx` | Assert zero adapter mutation for blocked paths, including stale UI requests. Verify mixed portfolios and unaffected exits. |

#### B. Read open positions from the underlying outward

One compact card shows the stock or index price against saved levels, contract identity, quantity,
expiration, entry cost, estimated mark and open P&L. Show both signed legs together. Prioritize one
reason to investigate, with quote times, Greeks and leg details available on demand. Never invent an
underlying, holding deadline or level for an older plan. Keep levels informational.

Live reconciles by account, order reference, execution ID and contract. A verified combo summary takes
precedence over its leg records. Without a summary, both sides must match in quantity. Conflicting
evidence or a missing broker leg means **Check positions**. Both signed legs count toward one spread.
The supported contracts are Orbit's standard USD options with a verified multiplier of 100.

The underlying can use a fresh last price. Each option requires a fresh two-sided market. The spread
mark is the long midpoint less the short midpoint. Delayed quotes carry a label. Estimated open P&L
equals the change from entry debit to mark times open units and multiplier, before fees. Missing or
stale quotes leave the estimate blank. Neither the previous close nor an isolated option last qualifies.
The order status check reads fills and positions without requesting quotes.

| Position display | Responsibility and public contract |
|---|---|
| `backend/models/live_options.py` and `src/types/liveOptions.ts` | Keep `OptionEvidence` (plan, orders, fills, holdings, quotes) on the backend. Mirror `OptionPosition` with legs, reconciliation state, underlying, levels, expiry, quote source and time, nullable mark and P&L, and attention reason. |
| `backend/domain/option_positions.py` | `reconcile_option(evidence: OptionEvidence) -> OptionPosition`. Count matched units once, use the verified multiplier and distinguish incomplete evidence from a closed trade. |
| `backend/services/live_options.py` and `backend/services/plan_order_status.py` | `async read_option_positions(engine: PlanEngine) -> dict[str, OptionPosition]`. Share fill interpretation with order status without fetching quotes there. Reuse the quote pool and deduplicate reads per snapshot. |
| `backend/services/live_snapshot.py` and `backend/services/live_trade_context.py` | Use reconciled quantities and net debit in Live. Attribute both legs once. Keep unknown risk out of numeric totals and mark incomplete coverage. |
| `src/orbit/foundation/live/api.ts` and `OrbitTradeCard.tsx` | Add optional `option_position: OptionPosition` to the card and route options to the dedicated view. Keep existing stock controls. |
| `src/orbit/foundation/live/components/OptionPositionCard.tsx` and `src/orbit/foundation/live/live.css` | `OptionPositionCard({ trade }: { trade: LiveOrbitTrade }): React.ReactElement`. Reuse theme tokens, reduced motion and existing authorized actions. |
| `backend/tests/test_live_options.py` and `src/orbit/foundation/live/LiveOptions.test.tsx` | Cover combined, separate, duplicate and incomplete fills, quote expiry, account switches, read-only reconnect and units. |

#### C. Compare contracts at the same stock levels

In Plans, Copilot compares long calls or puts and same-expiry debit verticals. Set a trigger,
target, invalidation, debit budget and expected move time. The expiration window is independent.
Presets are editable. The existing quick proposal uses its own single-expiry method.

- `GET /data/options/copilot/levels` supplies chart suggestions. `POST /data/options/copilot/compare`
  evaluates up to five strikes at each of up to three eligible expirations and returns at most eight
  ranked structures. Coverage identifies the sample. There is no fallback outside the requested window.
- Require fresh live quotes, verified standard USD contracts, two-sided option markets and implied
  volatility. Reject excessive spreads and thin reported volume. Compare one contract or one vertical
  at a time. The debit budget excludes commissions.
- Use the higher of the quoted opening debit and the model at the trigger plus $0.04. Round up to the
  price increment. Estimate each leg at both levels for the same instant using European Black–Scholes,
  current implied volatility and a 4.5% rate. Deduct $0.04 from the modeled exit. The estimate excludes
  dividends, early exercise and commissions. A modeled invalidation loss is no limit on the actual loss.
- Rank positive target gains by gain divided by the absolute invalidation loss. Require a loss above
  both $1 and 1% of debit. Repeat seven days later with IV four percentage points lower when possible.
  These scenarios do not measure win probability. Missing inputs or expired horizons suppress ranking.
- A selection requests a new quote for those exact contracts before staging a draft. Trade submission
  still requires the existing preflight and user confirmation. [Scenario 25](scenarios.md#options-trade-management)
  illustrates the comparison.

#### D. Manage a verified paper option position

Only the separate paper ticket may request a full or partial exit of a debit vertical. The existing
single-leg spread guard remains in force, including for shortcuts, Holdings and Flatten. No automatic
exit, rolling or replacement order is added. Stock controls remain unchanged.

| Endpoint under `/engine/live/option-exits` | Contract |
|---|---|
| `POST /preview` | Verify the paper account, plan revision, open units, contract identities, quotes, limit and route. Return a short-lived preview of gross proceeds, P&L before fees and remaining entry debit. |
| `POST /submit` | Require confirmation, signed preview and idempotency key. Recheck the order, ownership and market. Record the order reference and durable claim before attempting submission. |
| `GET /{plan_id}` | Read order evidence, executions and remaining signed positions. Treat unresolved or conflicting evidence as uncertain. |
| `POST /cancel` | Require confirmation and the exact order reference. Cancel only the verified working order. A cancellation request stays pending until confirmed. |

The ticket requests a DAY limit order for whole units. A vertical uses one net-credit combination
with the original leg ratios and a direct exchange common to both contracts. If routing is unsupported,
Orbit blocks the order. It never sends the legs individually. A common listed venue cannot guarantee
acceptance, liquidity or a fill. Verification so far used simulated broker sessions only.

For a closing vertical, reconcile the sale of the long leg with the buyback of the short leg. Count a
verified combination summary once. An incomplete pair without a summary cannot establish realized
P&L. On a lost acknowledgement, refresh status and inspect IBKR. Orbit does not resend on reconnect.

### Ideas shortlist and market scanner

Ideas → Setups is the landing view using **Design A (Shortlist with selected setup chart)** and continual rescanning while Ideas is open and connected:

- **Membership** runs every 20 seconds across Ideas tabs while visible and connected. Pause and hidden views stop new cycles. Failures back off for 40, 80 and 120 seconds. After 40 seconds a retained roster is stale. The adapter coalesces identical scans for 15 seconds and preserves the original source time. Local hygiene thresholds keep independent snapshot IDs even when the broker scan is shared.
- **Evidence** runs one batch of up to three contracts at a time, prioritizing visible rows and honoring pacing retries. Scanner and sector history share a limit of two concurrent requests and 30 starts per rolling minute. The 150-entry evidence cache is separate from completed history so changes to playbooks and market posture can reuse bars.
- **Prices** refresh two seconds after the previous read completes, for up to six visible or selected contracts. The Scanner tab follows its own six-row page. Warm reads never open subscriptions. Delayed quotes are labeled. Prices expire locally after five seconds. Evidence can borrow up to six unpinned stock lines while reserving ten free lines. Unused discovery lines expire after eight seconds and shared subscriptions stay open.
- **Data coverage** requires the last 20 completed exchange sessions for average dollar volume. Session turnover stays separate. Required broker filters must be verified for broker-only matches. Sector returns use matching completed sessions against SPY. Full daily histories are reused for up to an hour per connection and completed session. Intraday comparisons require fresh live quotes.
- **Fixture verification** used an in-process ASGI client with a fake adapter and 25 rows. Eight concurrent board requests shared one subscription. Forty cached board requests measured 0.238 ms median and 0.318 ms p95 including routing and serialization. These timings exclude network and Gateway latency.
- **Open real-Gateway acceptance**: Connected IB Gateway paper pacing under live RTH load, entitlement transitions, desktop sleep/resume, and packaged Tauri app verification remain separate acceptance steps.

### Market depth at the planned stock entry

Opt-in liquidity card beneath **Ideas → Chart** (`showLevel2Card`, off by default), implementing **Layout A (At the entry)** and **Quote only** fallback over the existing authenticated `/broker/ws` and `GET /engine/microstructure/{conid}` paths:

- **Scope & identity:** Only the active, visible stock chart subscribes to depth. `DepthStreams` verifies a SMART-routed `STK` contract before calling `reqMktDepth(contract, numRows=5, isSmartDepth=True)` and cancels with the exact `Contract` object and `isSmartDepth=True` on last release. Options, indices, scanner rows, watchlists, and multi-position fan-out are excluded.
- **Session, request-ID & coalescing:** One shared producer per `(connection_id, conid)` replays original `observed_at` and `sequence` to additional listeners. Broker errors are isolated strictly by the active `ib_async` `mktDepth` `reqId` (failing closed on ambiguous correlation). Outbound ordinary snapshots coalesce to at most 10 frames/s per book with a single latest-value slot per consumer and bounded slow-socket eviction; `317` reset and terminal denials flush immediately and invalidate queued frames. Empty or unrelated ticker updates do not advance the book clock.
- **Quotes & dated RVOL:** Best bid/ask reuses the existing shared quote stream / warm `TwsQuotePool` without overriding global market-data mode or consuming protected reserve lines. `build_microstructure_snapshot` coalesces 15-minute historical bar reads by `(connection_id, conid, completed_15m_bucket)`, counts each completed regular-session bar once, and includes only prior sessions with the same complete window. `rvol_as_of` is the end of the last completed interval. `rvol_sessions` is the actual sample count.
- **Display limits & safety:** Shows up to five distinct aggregated prices per side ascending left-to-right with shared max-size scaling, blue highlight for exact entry matches with explicit side labeling, an in-between marker (`No displayed order at this price`), or `Outside visible depth`. Unverified IBKR size units are not labeled as shares. Five seconds after the original depth observation, even after a replay, current sizes and entry comparisons hide under `No recent depth` with the last update time while independently fresh Level 1 quotes remain visible. Delayed quotes are labeled and frozen, stale, crossed, or conflicting feeds suppress derived comparisons. Narrow containers stack and clip outer levels while preserving both sides and disclosing the clipped range.
- **Repeatable offline checks:** `backend/.venv/bin/pytest tests/test_execution_assistant_stream.py tests/test_track3_chart_microstructure.py`, `npx vitest run src/orbit/foundation/ideas/domain/depthView.test.ts src/orbit/foundation/ideas/MicrostructureCard.test.tsx`, `npm run typecheck`, `npm run build`, and `npx playwright test src/orbit/foundation/ideas/Depth.browser.spec.ts`.
- **Remaining owner paper acceptance:** Live IB Gateway / TWS paper verification of SMART depth entitlements, IBKR size units, live `317` reset behavior, competing-session/capacity denials under RTH load, and desktop sleep/resume remain a separate owner session. Offline simulated results do not constitute live data acceptance.

### Agent model compatibility and deprecation handling (Phase 0)

Additive readiness and capability metadata over the existing three API-key providers (OpenAI, OpenRouter, and Vercel AI Gateway) without changing `DEFAULT_MODELS` or silently migrating stored selections:

- **Contracts & scoping:** `backend/models/agent_runtime.py` adds `ModelReadiness` (`effective_model`, `state` in `available | retiring | unavailable | unknown`, `retirement_date`, `replacement_candidate`) and immutable `CapabilityProfile` records keyed by `(provider, endpoint, model, task, schema_version)`. `backend/services/agent_model_catalog.py` implements pure `model_readiness(selection, catalog, as_of)`, `capability_profile`, and `supports_strict_json`. Published OpenAI API shutdown dates (including `gpt-4.1-mini` and `gpt-4.1` on `2027-01-14` with candidate `gpt-6-luna`, and `gpt-4.1-nano` on `2026-10-23`) are scoped strictly to direct OpenAI; OpenRouter and Vercel AI Gateway availability is evaluated independently from their own catalogs. Catalog presence and `custom_tools` never establish strict JSON schema support.
- **No-egress status & explicit UI selection:** Authenticated `GET /agent/status` returns `readiness` locally with zero upstream provider calls. `src/orbit/foundation/agent/AgentProviderSettings.tsx` displays one inline notice when the active model is `retiring` or `unavailable`, supports explicit selection through the existing `AgentModelPicker` (and optional draft-only candidate prefill), never auto-saves, and preserves `share_positions: false` reset on save.
- **Model validation.** Resolve the provider default before checking a choice. Built-in, catalog and custom selections use the earliest valid retirement date for that provider. The sidecar rejects changes to known unavailable models, including after a catalog-based denial. Existing unavailable connections show capabilities as off and allow privacy edits. Catalog checks use only explicitly fetched data, cached for five minutes on the sidecar and invalidated on key changes.
- **Migration gate:** `DEFAULT_MODELS`, `providerDisplay.ts`, and `providerModelCatalog.ts` remain unchanged in Phase 0. Real-provider synthetic tests for `gpt-6-luna` across direct OpenAI and both gateways (including `reasoning_effort: "none"` for Chat Completions tool calling and output token caps) remain an owner-authorized step before changing defaults.

### Local setup comparison (Phase 1)

Embedded local evidence summary and expandable side-by-side comparison inside **Ideas → Setups**, working entirely without an API key, backend changes, or incremental broker/provider requests:

- **Ranking parity & provenance:** `compareMatchedRows(a, b)` in `src/orbit/foundation/ideas/domain/discoveryRows.ts` exposes the first deciding factor (`sector_mapping`, `sector_strength`, `rs_percentile`, `symbol_tie`, `conid_tie`, `equal`) while keeping `sortDiscoveryRows` byte-for-byte equivalent. `useDiscoveryData.ts` captures a per-row `RowStamp` (`metadataByConid`) at batch publication (connection, snapshot, batch checked time, validity deadline, session date, `daily_as_of`, `intraday_as_of`, posture, `rules_revision`, `leader_revision`) and removes it in lockstep on errors, expiry pruning, and resets.
- **Eligibility & truthfulness:** `buildComparison(input, nowMs)` in `src/orbit/foundation/ideas/domain/setupComparison.ts` resolves the active playbook (`chosenPlaybook` then `primaryPlaybook`), verifies active match status on the selected row and up to two distinct peers from `rankedVisibleRows`, requires matching scan sessions and completed daily dates (plus completed intraday cutoff for ORB), rules revision, posture, unexpired `valid_until`, and current board membership under the active preset for broker-only rows and the broker filter (while allowing benign `snapshot_id` rotation and broker-less watchlist/leader rows). Valid zeros are preserved, delayed quotes are excluded from live distance comparisons, misaligned sector dates or differing RS leader revisions omit the affected comparative claim with an explicit limitation, and Near/pending/dropped/failed rows produce no comparative conclusion.
- **Stable chart & safe refresh:** `useSetupComparison` pins structural facts while projecting live quote distances (or clearing them on expiry/disconnect) and resets across connection changes. When rules, peer membership, or structural facts drift while expanded, outdated conclusions hide immediately under **Evidence changed** with a local **Refresh comparison** action. The previous scan shows historical results without live distances or rank highlights. If no peer remains, refreshing returns focus to the shortlist heading. `Setups.tsx` keeps `SetupPreview` stably keyed so the candlestick chart and open rule details never remount across expand/close, and Escape/Close restores focus to the Compare trigger or falls back to the `Setups` heading.
- **Repeatable offline checks:** `npx vitest run src/orbit/foundation/ideas/domain/discoveryRows.test.ts src/orbit/foundation/ideas/domain/setupComparison.test.ts src/orbit/foundation/ideas/useIdeasDiscovery.test.tsx src/orbit/foundation/ideas/Discovery.test.tsx`, `npm run typecheck`, `npm run build`, and `npx playwright test src/orbit/foundation/ideas/SetupComparison.browser.spec.ts`.

### Verified sidecar comparison evidence (Phase 2A)

- **Optional opaque references:** `Evidence.evidence_ref` and `SectorRotationRow.sector_ref` attach unguessable server-local tokens (at least 128 random bits) to discovery responses without altering existing response shapes, ordering, filters, or cached `Evidence` objects. Old responses without these fields remain valid.
- **Bounded registry & pure resolver:** `DiscoveryEvidenceService.comparisons` (`ComparisonRegistry`) retains up to 512 row versions, 8 sector strip versions (120 s max lifetime without sliding on repeated reads), and 32 board scopes per active connection generation and hashed local single-account guard. `domain/agent_comparison.py` (`build_snapshot`, `build_facts`, `comparison_key`) and `services/agent_comparison.py` (`resolve_comparison`, `revalidate`) reconstruct comparable evidence locally using `MarketAssessmentService.peek_current_assessment()` with zero network calls, writes, or external provider requests.
- Each broker result is bound to its preset and filter settings. A watchlist can independently qualify a stock only while the stock is still on that list. The opening-range spread expires five seconds after the bid and ask were observed, even if a newer trade arrives.
- **Repeatable offline checks:** `cd backend && .venv/bin/pytest tests/test_agent_comparison.py tests/test_comparison_lifetime.py tests/test_discovery.py tests/test_discovery_acceptance.py -q`.

### Setup comparison challenge backend (Phase 2B, live calls disabled)

- **Closed production default:** `POST /agent/comparison/challenge` is authenticated via `SidecarSecurityMiddleware`, sets `Cache-Control: no-store`, caps requests at 8 KiB with sanitized 422 errors, and uses `PRODUCTION_POLICY` (zero approved routes), returning HTTP 200 `{status: "unavailable", code: "disabled"}` before evidence resolution, Keychain reads, or HTTP traffic. Live comparison model traffic remains disabled.
- **Categorical review & strict verification:** `domain/agent_challenge.py` (`build_options`, `build_packet`, `validate_choice`) derives up to four peer-over-A objections (`O1`–`O4`) with same-peer counterpoints and recheck codes, strips `source`, symbols, metrics, dates, and refs from `ReviewPacket`, and rejects any choice whose meaning changed after 2A `revalidate(...)`.
- **Simulated provider adapters & concurrency:** `Provider.structured_review` exercises OpenAI Responses (`store: false`, `text.format`), OpenRouter (`provider.only`, `allow_fallbacks: false`, `require_parameters: true`, `data_collection: deny`, `zdr: true`), and Vercel AI Gateway (`providerOptions.gateway.only`, `zeroDataRetention: true`) through `httpx.MockTransport` with strict JSON parsing, 64 KiB response cap, zero retries, and a 6 s monotonic deadline. `ComparisonChallengeService` enforces one foreground job, exact duplicate coalescing, latest-only replacement, and invalidation on settings/key mutations. Both gateway simulations require an explicit model and a matching upstream in every reply. The six-second budget includes the initial local checks.
- **Repeatable offline checks:** `cd backend && .venv/bin/pytest tests/test_agent_challenge.py tests/test_agent_challenge_provider.py tests/test_sidecar_boundary.py -q`.
### Interactive Agent challenge below the table (Phase 2C, Design A, live calls disabled)

- **Closed production default:** `AgentStatus` adds only an optional frontend hint `comparison_challenge_available?: boolean`. When absent or `false` (the current sidecar default), **Ideas → Setups** retains the exact Phase 1 local comparison experience with zero challenge controls, zero extra status/model queries, and zero outbound requests.
- **Design A below-the-table review:** For an enabled synthetic capability with a configured credential, an available or retiring `readiness.effective_model` consistent with the saved selection, and verified opaque references (`evidence_ref`, common `sector_ref` when relying on sector facts, and current board `snapshot_id` when broker-dependent), an expanded comparison shows "What could weaken `<SYMBOL>`’s case?" with one **Challenge comparison** action beneath the ordering explanation. Clicking sends one authenticated `POST /agent/comparison/challenge` request (`selection`, `expected_provider`, `expected_model`, `request_id` only — zero symbols, prices, notes, or raw fingerprints) with synchronous double-click protection, `AbortController`, and an 8 s bounded client timeout covering the 6 s server budget.
- **Strict client verification & evidence highlights:** `domain/setupChallenge.ts` (`challengeAvailability`, `bindChallenge`, `toChallengeRequest`, `verifyChallenge`) validates exact response keys, `request_id`, role aliases (`A` selected, `B`/`C` peers in peer array order), supporting/counterpoint fact IDs, exact recheck enum mapping, raw unrounded numeric direction (preserving valid zeroes and formatting tiny leads as `less than 0.1 pp`), non-contradicting limitations, and `valid_until` clamped to local evidence expiry. Verified reviews replace the ordering note with one compact **Agent challenge** card, highlight the peer's winning cell in warm amber (`--warn`) and the selected stock's verified counterpoint cell in green (`--up`) by `conid` and factor key with accessible cell labels, and keep the chart-side evidence summary concise without duplicating the objection.
- **Finding lifetime.** Quote expiry removes the distance to the level. The review stays visible only until its own verified deadline, the row deadline or the required broker membership deadline, whichever comes first. Refreshing a board ID alone cannot revive rejected references.
- **Cancellation, invalidation & stability.** Escape cancels a pending challenge before closing the comparison. Cancel or Dismiss restores the prior note, full summary and focus when the action remains available. Evidence/scope/model/credential changes, disconnects, hidden page (`visibilitychange`), close, refresh, or expiry abort in-flight work and clear stale findings immediately, while benign `snapshot_id` rotations retain verified findings without sliding the original `valid_until` deadline. A `disabled` reply removes the trigger for the affected capability, and a server `changed` reply is dismissible without looping on the same rejected references.
- **Repeatable offline checks:** `npx vitest run src/orbit/foundation/ideas/domain/setupChallenge.test.ts src/orbit/foundation/ideas/useSetupChallenge.test.tsx src/orbit/foundation/ideas/Discovery.test.tsx`, `npm run typecheck`, `npm run build`, and `npx playwright test src/orbit/foundation/ideas/SetupComparison.browser.spec.ts`.

## 8. Known risks and non-goals

- `@ui-sdk/react` is beta; wrap it behind small adapters and pin the tested version.
- TWS historical depth, Greeks entitlements, day-trade fields, stop modification in OCA, and timed exits require paper
  verification. Do not display inferred values as confirmed broker behavior.
- The current RS service covers only a limited list, the current posture path uses Client Portal, and the current
  adapter does not support options. These are Phase 1 gaps, not production-ready features.
- A disconnected Orbit cannot cancel or modify orders already resting at IBKR. The UI must state what remains at the
  broker and must not claim a locally scheduled exit will run while the sidecar is unavailable.
- Consumer AI providers may receive position data only when the user enables sharing. Orbit must work fully without
  an agent.
- The prototype's timers, quotes, broker responses, and agent responses are simulated. Do not use prototype latency or
  output as validation evidence.
- Out of scope for v1: scans, account performance curve, transactions ledger, news, pre/after-hours, short selling,
  averaging down, spreads, multi-leg options, option brackets/automatic targets, multiple accounts, non-USD positions,
  memory Level 2, and away notifications.
