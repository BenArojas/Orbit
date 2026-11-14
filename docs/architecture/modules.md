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

- Orbit is decision support, not an autonomous trading system.
- Preview is allowed for paper and live accounts.
- Paper mutations are allowed without real-money confirmation.
- Live place, reply, cancel, and modify are allowed only through the policy-backed
  real-money confirmation flow.
- Unknown accounts, unreachable policy, rejected decisions, or incomplete live
  confirmation data fail closed.
- The backend reevaluates policy before forwarding a mutation to IBKR.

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
The approved redesign's Phase 10 gate continues to govern live trading.
