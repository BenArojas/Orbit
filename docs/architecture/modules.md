# Orbit Module Boundaries

Orbit is one Tauri application with one FastAPI sidecar and one SQLite database.
It contains two product modules and a shared execution assistant:

- **Parallax:** technical analysis, screening, watchlists, and alerts.
- **MoonMarket:** portfolio, account, options, and order workflows.
- **TWS Assistant:** live execution planning and broker workflow support.

## Product Purpose

Agreed starting purpose, 2026-10-11: Orbit helps a self-directed trader understand
the market, find candidates, create and track a plan, then execute and manage it
through the appropriate IBKR workflow, with clear evidence and explicit user
control. This states the product goal; it does not imply that all stages are
currently connected or approve new execution behavior.

## Shared Orbit Ownership

- `OrbitModuleEntry` owns top-level authentication access to module routes.
- Orbit account context owns account hydration, selection, and paper/live mode.
- Trading Safety owns the order-mutation policy vocabulary and confirmation copy.
- `InstrumentIdentityService` owns `conid`-to-display identity in `instruments`.
- `IBKRService` owns Client Portal transport; execution adapters hide its wire
  details from domain services.
- Shared frontend transport lives in `sidecarClient`; product endpoints remain
  in module-local API files.

## Instrument Identity

`conid` is the universal cross-module instrument key. Never persist or link
records across modules by ticker text. Symbols and names are display metadata.
The `conid_cache` lookup direction remains separate from the `instruments`
display-identity cache.

## Trading Safety

- Orbit is decision support, not an autonomous trading system. Every trade starts
  from a versioned plan sized by the local Python sidecar.
- Both verified paper accounts (ports `4002` / `7497` with a single `DU…`
  account) and verified live accounts (ports `4001` / `7496` with a single
  `U…` account) are supported once connected in Settings (Phase 10, D61).
- Unknown, disconnected, multi-account, or port/prefix-mismatched identities fail
  closed on every order mutation. Plans are bound to their originating
  `account_hash` so paper plans cannot submit on live accounts or vice versa.
- Backend D14/D15 risk classification governs both paper and live accounts:
  - **D14 risk-adding actions** (arm/submit a plan, widen a stop, remove a
    protective stop) require a 400 ms trusted human hold (`confirmed_hold: true`)
    and re-check all send-time guardrails (RTH, fresh quote, spread, chase limit,
    buying power, max risk, daily realized loss, cooldown, reconciled ledger).
  - **D15 risk-reducing actions** (exit, tighten stop, stop to entry, Target 1
    fork choices, cancel unfilled remainder, cancel armed entry, cancel non-stop
    working orders, protect an unprotected stock holding, Orbit-only Flatten)
    execute in one click or one key without a hold and stay available while
    risk-adding guardrails are locked.
- The Agent can never place, modify, or cancel orders, edit guardrails, or view
  order controls (`data-agent-hidden`) or credentials (`data-agent-secret`).

## Module Rules

- MoonMarket owns account/portfolio/order product behavior but consumes shared
  Orbit account, identity, safety, and execution boundaries.
- Cross-module behavior is introduced through a small Orbit-owned interface, not
  by importing another module's component internals.

## Detailed Decisions

- `docs/superpowers/specs/2026-06-06-account-context-module-design.md`
- `docs/superpowers/specs/2026-06-06-instrument-identity-module-design.md`
- `docs/superpowers/specs/2026-06-06-orbit-module-entry-seam-design.md`
- `docs/superpowers/specs/2026-06-06-trading-safety-module-design.md`

## Phase 2 boundary

The new persistent Python plan engine owns decimal sizing, revision identity,
package previews, and guardrail evidence. It exposes no order mutation route;
Phase 5 integrates human-confirmed submission. The paper experiment CLI is a
separate owner-authorized development diagnostic, not an app-agent capability.
Phase 10 live trading is enabled with strict port/account-prefix parity,
plan-to-account isolation, and the D14/D15 backend policy above (D61).

## Agent Co-Pilot Boundary

The Orbit Agent remains strictly decision-support only: it exposes read-only MCP
market tools (`market_quote`, `ticker_technicals`, `playbook_evaluation`), NDJSON
turn streaming (`/agent/turn/stream` via `sidecarPostStream`), Morning & EOD
session briefs (`/agent/brief`), thesis note parsing (`/agent/thesis/parse`),
and a `PlanEngine`-sized draft bridge (`/agent/thesis/setup-draft`) that opens
an unsaved chart draft without ever saving or submitting broker orders.
