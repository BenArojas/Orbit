# Frontend Architecture

This is the canonical guide for Orbit's React/Tauri frontend.

## Boundary

- React and Tauri present local UI; all application data flows through FastAPI.
- `src/lib/sidecarClient.ts` alone owns sidecar transport mechanics and
  `ApiError`.
- `src/lib/api.ts` owns Orbit shell, gateway, and authentication contracts.
- Product contracts live in `src/modules/parallax/api.ts` and
  `src/modules/moonmarket/api.ts`.
- Module APIs use `sidecarRequest`; components do not call `fetch` directly.
- `sidecarSession.ts` obtains an in-memory launch credential from the narrow
  Rust `sidecar_session` command. No browser storage, URL, or DOM field holds it.
  The transport attaches it to HTTP requests and both streaming hooks offer it
  as a WebSocket subprotocol.
- Rust launches the sidecar in development and packaged builds. Generic shell
  spawn/execute/stdin capabilities are not granted to the webview.
- Browser-only Vite is not an authorized mutation client. Use Tauri for working
  application flows, and never add a Vite environment-variable credential.

## State and UI

- Desktop builds use the platform WebView: WebKit on macOS and WebView2 on
  Windows. The bundle sets macOS 12 as its minimum and installs WebView2 using
  the download bootstrapper. No minimum WebView/browser feature baseline is
  currently specified; retain compatibility fallbacks for newer web APIs until
  the supported runtime versions are explicitly decided.
- TanStack Query owns server state and request caching.
- Zustand owns shared client/UI state; `useState` owns local component state.
- WebSocket subscriptions stay behind hooks rather than individual components.
- The retained `/ws` product stream now receives TWS-derived updates through a
  backend compatibility bridge. Existing quote labels distinguish live, delayed,
  frozen, and unknown feeds; the backend alone decides entry-data eligibility.
- The shared IBKR status menu connects only IB Gateway / TWS paper and reports
  backend startup failures separately. Client Portal setup/login controls are
  unmounted; retained legacy components are not app entry points.
- Settings includes a paste-list watchlist import (D58). Every symbol must
  resolve to one USD stock via TWS or the whole import is rejected; all
  watchlist edits are local. Settings also holds owner sector-ETF overrides
  (D57), which win over IBKR's classification.
- Market posture is `healthy`, `selective`, or `defensive`. RS notices explicitly
  limit coverage to 30 leaders; an omitted name has unknown RS, not a lagging rank.
- React Router defaults to the plan-agent shell: Ideas, Plans, Live, Review,
  and Settings. Each screen is lazy-loaded. Retained module routes lazy-load
  their existing providers; Parallax keeps its internal Zustand navigation.
- Reuse existing `src/components/ui` primitives and Tailwind/CSS tokens.
- Keep pages/layouts thin; put reusable stateful behavior in hooks and domain
  behavior in the Python sidecar.

## Structure

- `src/orbit/`: shared shell, providers, account context, and OrderTicket.
- `src/modules/`: Parallax and MoonMarket product surfaces/contracts.
- `src/components/`: reusable feature and UI components.
- `src/hooks/`: shared queries, mutations, and subscriptions.
- `src/store/`: shared Zustand stores.
- `src/lib/`: transport and framework-neutral utilities.
- `src/types/`: shared type-only modules with no imports (for example
  `types/chart.ts` owns `Timeframe`, so module APIs never import a store).
- Inside a feature folder, `api.ts` owns transport, `*Keys.ts` own React Query
  keys, pure `*.ts` files own layout and formatting math, `use*.ts` hooks own
  queries, mutations, timers, and keyboard effects, and `.tsx` files render.
  UI files never call `sidecarRequest` directly; they go through the feature
  `*Api` object.

## Commands

```bash
npm run tauri dev
npm run typecheck
npm run build
npm test -- <focused-file>
```

Use `docs/testing.md` before adding or reading tests.

## Phase 3 UI foundation

- `src/orbit/foundation/` owns the UI SDK shell, persistent agent dock,
  command palette, test action workspace, and trusted-input controls.
  The SDK/core versions are pinned together. Concrete and Warm Graphite tokens
  follow `docs/design/2026-11-12-plan-agent/mockups/theme.css`.
- Risk-adding test controls require a trusted pointer or Enter/Space hold of
  at least 400 ms, independent of reduced motion. Release, focus loss, price
  changes, and plan revisions invalidate it. Risk reduction uses a single
  trusted click/key; trade shortcuts ignore editable fields and synthetic events.
- `agentBridge.ts` defaults to deny, allowing only navigation to Ideas, Plans,
  Live, Review and setting idea notes. Trade controls and private regions use
  `data-agent-hidden`; secret fields must use `data-agent-secret`. The sidecar
  launch credential remains exclusively in the existing in-memory transport.
- No provider or broker submission is connected to this shell. The unavailable
  agent never blocks navigation or test actions. Position-sharing consent
  defaults off; only consent and Pro details persist in `orbit.ui-preferences`
  browser storage. Theme continues to use the existing settings API.
- Initial settings hydration shares a query-client read and retries startup
  network failures once per second, up to 120 retries, without blocking the
  shell. HTTP/auth errors and settings mutations are not retried. The command
  palette explicitly focuses its search input when opened.
- Run `npm test` and `npm run build`, then `npm run test:ui` against the built
  output. The colocated browser test launches a bounded static fixture and
  Chrome, then closes both; no development server or broker is required.

## Detailed Decision

- `docs/superpowers/specs/2026-06-07-sidecar-client-contracts-design.md`

## Phase 4 Ideas

- `src/orbit/foundation/ideas/` owns the Ideas data contracts and views inside
  the existing shell. The shell supplies the shared query client. Settings
  reuses the paper-only Gateway connection control.
- Setups evaluate the union of saved leaders and local watchlists in explicit
  batches of ten, showing evaluated/unavailable counts and per-rule evidence.
  Published RS coverage remains top-30-only; omitted names have unknown rank.
  Market refresh and playbook saves invalidate evaluations.
- The price-chart module alone loads Lightweight Charts and the existing
  drawing layer. It detaches drawings before destroying the chart, resizes
  with its container, and keeps indicator labels/readings outside price action.
  Compare uses SVG to render Python-aligned returns, ratios, and verdicts.
- Playbook posture switches and evaluation parameters persist through the
  authenticated engine API. Stop-reference parameters remain unchanged for
  Plans. Thesis notes survive navigation in memory and clear when Orbit closes.
- Alerts use the existing local scanner: price alerts check completed 5-minute
  closes every 60 seconds while Orbit and Gateway run. There are no away
  notifications or broker orders. Drawing write failures produce visible errors.
- `Ideas.browser.spec.ts` uses production routers, Python calculations, and a
  temporary SQLite database with a fake data provider. Its explicit
  `ORBIT_IDEAS_GATEWAY=1` mode instead uses paper Gateway reads and an isolated
  copy of the public RS cache. Both modes close their bounded servers and DBs.

## Phase 5 Plans and submission

- Plans uses the authenticated engine API for durable drafts, watched plans,
  accepted immutable revisions, preflight snapshots, human-confirmed paper
  submission, armed-order cancellation, and broker order status. Live retains
  the foundation test workspace; its browser test still exercises trusted holds.
- Draft editing shows an old/new diff before acceptance. The per-draft risk
  slider requests Python sizing after a debounce; the UI never calculates size.
  Stock contracts resolve from a ticker. Options reuse the existing read-only
  expiry/strike/contract APIs to select a call or put; an exact contract ID
  remains available. Changing the selection clears the prior contract and
  invalidates sizing/review. Premium limits are entered by the owner, not
  inferred from an unavailable quote. Options show manual-exit scope, never
  automatic brackets.
- Shared risk sizing lets the owner select up to three saved alternatives and
  resize all through Python. Each alternative receives the full budget, not a
  split. An old/new budget review precedes atomic acceptance. Selected-plan
  revision changes reset the proposal so stale sizing cannot be accepted.
- Watched cards poll a read-only price check every 15 seconds while the Plans
  page is visible. They label the response as a past snapshot, disclose delayed
  data and RTH status, and hide prior results after a failed refresh. No
  background/away notification or broker-side trigger is promised.
- Preflight reports quote type/time and plain-language blocks. A failed refresh
  removes the previous result. Revision changes remount the console, discarding
  the old preview. Failed saves keep the editor open without pretending success.
- Submission wires the trusted 400 ms `RiskAddingButton` hold to
  `POST /engine/plans/{id}/submit` for the exact accepted revision. The hold
  invalidates on revision, preflight, or quote changes. Supported long
  single-leg options submit without brackets and display explicit manual-exit
  labeling.
- `OrderStatus.tsx` renders broker-reconciled order status from
  `GET /engine/plans/{id}/order-status`, including truthful
  `disconnected_at_broker`, `interrupted`, and `guardrail_canceled` states.
  Armed entries expose a one-click `RiskReducingButton` wired to
  `POST /engine/plans/{id}/cancel-entry` (available even when guardrails lock
  new risk). Order controls, draft editors, and saved plan cards remain hidden
  from the agent (`data-agent-hidden`).
- `Plans.browser.spec.ts` uses `backend/tests/plans_fixture.py`, the production
  engine/router, a temporary database, and a fake broker with stateful order
  lifecycle simulation. It covers sizing, revisions, persistence on reload,
  chase refusal, save and preflight failures, shared stock/option sizing,
  trusted 400 ms submission, idempotent retry/interruption recovery, one-click
  armed cancel, guardrail auto-cancellation, truthful disconnected status, long
  single-leg option submission without brackets, and both themes at four widths.
  No real Gateway is contacted.

## Phase 6 Live screen

- `screens/Live.tsx` composes the header, disconnect banner, catch-up card,
  trade cards, and holdings. Logic lives in `live/use*.ts` hooks
  (`useLiveSnapshot`, `useLiveActions`, `useLiveShortcuts`,
  `useCatchUpVisibility`, stop/exit/holding mutations, widen, settled-stop,
  Escape, and Target 1 fork countdown and keys). `OrbitTradeCard.tsx`,
  `HoldingsTable.tsx`, `HoldingsTreemap.tsx`, `HoldingsLeaders.tsx`,
  `AccountStrip.tsx`, and `WorkingOrdersPanel.tsx` render; `treemapLayout.ts`,
  `holdingsDisplay.ts`, and `stopRailScale.ts` are pure. Plans follows the same
  pattern: `screens/Plans.tsx` composes `plans/PlanEditor.tsx` and
  `plans/PlanCard.tsx`, backed by `usePlanDraft`, `usePlanSubmission`, and the
  other `plans/use*.ts` hooks.
- `src/orbit/foundation/screens/Live.tsx` and `src/orbit/foundation/live/`
  (`api.ts`, `StopRail.tsx`, `WidenInline.tsx`, `TargetFork.tsx`,
  `CatchUpCard.tsx`, `HoldingsPanel.tsx`, `live.css`) replace the placeholder
  `TestWorkspace` on `/live`. `TestWorkspace` remains mounted on
  `/foundation-test` so `PlanAgentShell.browser.spec.ts` continues testing the
  399/400 ms trusted-hold boundary, reduced-motion behavior, and typing
  exclusions without weakening any Phase 3 safety test.
- Live renders active Orbit trades (P&L, worst-case disclaimer, partial-fill
  actual-risk banner with one-click `Cancel the rest`, interactive `StopRail`
  where dragging up tightens immediately and dragging down opens `WidenInline`,
  Target 1 fork with 45-second `Keep plan` default and `1`–`3` shortcuts, and
  newest-first event timeline), an inline `CatchUpCard` (never a pop-up) for
  durable events and unmatched executions/position changes, a truthful
  disconnected banner, and Orbit-only `Flatten Orbit trades` (`Shift+F`).
- `HoldingsPanel.tsx` displays non-Orbit holdings in `List`, `Treemap` (plain
  SVG with diagonal hatch stripes on options and fit-tested labels + legend),
  and `Leaders` (`% gain`, `$ gain`, `Size`), with option badges/expiry/DTE/at-risk
  value, inline `Protect it` for unprotected stocks, one-click individual
  `Close`, and `Working orders` (one-click entry cancel vs 400 ms trusted hold
  to remove a protective stop). All trade controls are hidden from the agent
  (`data-agent-hidden`).
- `Live.browser.spec.ts` uses `backend/tests/live_fixture.py`, the production
  engine/live router, a temporary SQLite DB, and a stateful fake broker to
  verify Scenarios 11–16 & 20 across both themes and four widths.
