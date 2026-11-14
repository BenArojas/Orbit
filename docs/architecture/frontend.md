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
