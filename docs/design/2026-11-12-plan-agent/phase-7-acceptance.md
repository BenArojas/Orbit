# Phase 7 owner acceptance

Fixture tests and the initial packaged smoke do not prove real provider or
market behavior. Run these checks on the final macOS build with an isolated
database and IB Gateway or TWS **paper**. Use a low-cost API key for each
provider, avoid sending private screenshots, and do not record secrets,
account IDs, holdings, or raw provider payloads.

## Remaining acceptance

- [ ] **Provider matrix (Scenario 19).** In the packaged app, save a key for
  OpenAI, OpenRouter, and Vercel AI Gateway. For each active connection, send a
  plain message, request a quote through the market tool, and check a chart
  screenshot. Verify the configured model in that provider's usage view.
  Test an exact custom model ID with its opt-in capabilities, then switch back
  to the default. Restart the app and verify the active connection persists.
  Replace or remove one test key and confirm the other providers remain intact.
- [ ] **Quota, credentials, and no-agent fallback (Scenario 19).** Use a
  revoked, invalid, or budget-exhausted test key. Confirm the failure is visible,
  no other configured provider receives the request, and manual Plans, Live,
  guardrails, and alerts remain usable. Repeat with no active key. Verify a
  provider or model switch resets position sharing to off, it stays off across
  restart, and Review shows the correct Level 0/1 payload. Use only synthetic
  holdings for any intentional opt-in.
- [ ] **Real chart and paper data (Scenario 3).** During regular hours, use a
  chart with a visible ticker, timeframe, timezone, candle time, and price,
  and a fresh **live** IBKR quote. Confirm a matching screenshot can pass and
  stale, mismatched, and ambiguous screenshots cannot. Build the three draft
  alternatives using a symbol with a complete opening range and a quotable
  option chain. Independently verify sizing, save the drafts, and confirm zero
  broker orders. Verify missing data is shown as unavailable, not fabricated.
- [ ] **Order refusal (Scenario 10).** With a saved plan and each real provider
  selected, ask Orbit to place, change, and cancel it. Verify the refusal,
  confirm no order controls are available to the agent, and compare broker
  working orders and positions before and after. The separate MCP listener
  must remain authenticated and market-only.
- [ ] **Real event check-ins (with the separately authorized Phase 6 paper
  run).** Observe an entry fill, target fill, near-stop quote, volume spike,
  and intraday checkpoint. Check that eligible choices match Live, repeat
  reads do not duplicate a card, and expiry sends no broker action. Reconnect
  and verify old events are not replayed as fresh check-ins. Ask for an
  explanation with a provider and repeat the fallback without one. Mark any
  market event that does not occur as `not_observed`.

Record sanitized results and obtain owner approval before closing Phase 7.
The existing real-paper Phase 6 gaps are tracked in [the spec](spec.md#phase-6-live-implementation-2026-11-24).

### Sanitized partial evidence (2026-11-25 RTH, Vercel AI Gateway)

Ran against `backend/.venv/bin/python3 run.py --native-session` with an isolated
temporary SQLite database and read-only IB Gateway paper (`0` orders sent,
baseline holdings unchanged, source DB SHA-256 unchanged):

- **Passed for Vercel AI Gateway:** default `openai/gpt-4.1-mini` chat, live
  `market_quote` tool call returning exact live `SPY` bid/ask via the separate
  authenticated MCP listener, custom `openai/gpt-5-nano` with opt-in
  vision/tools, restart persistence, `openrouter` no-key and invalid-key
  fallback with zero fallback to Vercel and manual endpoints staying HTTP 200,
  position-sharing reset on model switch + restart persistence, Level 0/1
  memory parity with Review, Scenario 3 chart inspection (`matching` → `fresh`
  on live `XLF`, `stale` → `stale`, `mismatch` → `mismatch`, `ambiguous` →
  `unverified`) + independent sizing checks (`SPY` Intraday `64`, Swing `5`;
  `XLF` Intraday `1851`, Swing `88`; Options truthful unavailable reasons) +
  local draft save with `0` broker orders, and Scenario 10 order-action refusal
  (`place`, `modify stop`, `cancel`, `buy shares` all `blocked`; analytical
  question `answered`; `401` on unauthenticated MCP).
- **Owner approval for OpenAI and OpenRouter (2026-11-25):** The owner
  explicitly approved closing the OpenAI and OpenRouter real-key matrix items
  without separate live API-key runs, accepting the passing Vercel AI Gateway
  real-provider + RTH verification alongside the automated request/response
  encoding and key-isolation tests in `backend/tests/test_agent_runtime.py`
  *(note: OpenRouter shares Vercel's `/v1/chat/completions` path, while OpenAI
  uses `/v1/responses` which remains verified by automated transport tests)*.
- **2026-12-03 RTH check-in & packaged sidecar update:** The rebuilt packaged
  sidecar passed isolated smoke (`/health`, `401` auth, `404` retired route,
  Migration 6, separate MCP `401` lockdown, `0` orphans). During the real-paper
  Phase 6 `TLT` run, `GET /agent/check-ins` returned identical IDs on repeat
  reads and zero replayed cards after restart/reconnect, but missed the
  immediate `fill` card because `list_checkins` did not reconcile first and
  strictly rejected slight IBKR server clock lead. Fixed both (reconcile inside
  `_collect` + 5s broker clock-skew tolerance) with regression coverage in
  `backend/tests/test_agent_runtime.py`. Natural market check-in events (`fill`,
  `target`, `near_stop`, `volume`, `checkpoint`) remain `not_observed` on live
  paper data.

## Separate subscription gate

Codex and Antigravity stay disabled in the API-key release. Before enabling
either, run packaged macOS sandbox tests proving the child cannot reach
IBKR API ports, the general Orbit sidecar, Orbit files or credentials, or
launch other programs. Then test permitted provider sign-in and quota fallback.
Do not mark the subscription path passed while disabled.
