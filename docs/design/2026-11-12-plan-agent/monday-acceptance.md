# Acceptance backlog for Monday, 2026-11-16

Phase 5 remains in progress. A passing fake-broker workflow is not proof of
IBKR order behavior. Do not enable submission, waive RTH/quote/identity gates,
or advance to Phase 6 because the market reopens.

## Sunday read-only capability result

Production adapter on paper port 4002, using a temporary SQLite database:

- Exactly one paper-format account verified, without recording its identifier.
- SPY resolved to 756733; NVDA resolved to 4815747.
- Five daily historical bars returned for each symbol.
- Buying-power observation reported fresh.
- With the full 20-second deadline, quote reads returned unknown type/freshness
  and `entry_data_eligible=false` for both symbols. Entries remain blocked.
- NVDA import failure reproduced on an unfiltered lookup (IBKRRequestError 422),
  while the stock-only lookup resolved correctly on the same connection.
  The stock-only paste importer now explicitly requests STK contracts.
- After that fix, the full Ideas Gateway browser journey passed in 58.8 seconds.
  This is data/UI acceptance, not broker-trading acceptance.
- Sanitized capability receipt: [Sunday data](paper-evidence/phase5-data-2026-11-15.json).

Repeat with Orbit closed, so its fixed client ID is not in use:

```bash
backend/.venv/bin/python scripts/check-paper-data.py
```

The diagnostic has no order calls, suppresses account-bearing broker logs,
bounds each read, closes its connection, and deletes only its temporary DB.

## Ready for read-only or local acceptance

- [x] Fresh live or streaming-delayed bid/ask during RTH; verify the displayed
  type/time and that stale/frozen/unknown quotes remain blocked.
  *(Verified 2026-11-23 RTH via `check-paper-data.py` and `check-phase1-paper.py`:
  SPY/QQQ/NVDA/IREN returned `live` + `fresh` + `entry_data_eligible: true`,
  buying power `fresh`, and `check-phase2-engine.py` returned `eligible: true`
  with `blocks: []`.)*
- [x] Live watch-price proximity transitions (`waiting`/`near`/`at_entry`/`past_limit`)
  and eligible vs chase preflight on a non-held symbol.
  *(Verified 2026-11-24 RTH, `11:28–11:29 ET`, on unheld `SPY` (`756733`):
  `live` + `fresh` + `regular_hours: true`, `order_submission: false`, 0 orders;
  all four watch-proximity states and eligible-vs-chase preflight verified, and
  a transient `$0.04` spread vs `$0.03` default `max_spread` also confirmed the
  spread guard.)*
- [x] Gateway disconnect/recovery fail-closed behavior and no stale success
  after a failed refresh.
  *(Verified 2026-11-23: `watch_status` raised `IBKRConnectionError`, `preview`
  raised `TwsPlaceOrderGuardError: not_connected`, and reconnect returned
  `unavailable` with no stale success.)*
- [x] Stock drafting and ticker identity, contract tick validation, shared risk
  across three manually authored alternatives, accepted revisions, and reload.
  *(Verified 2026-11-23 on real NVDA contract metadata across intraday stock,
  swing stock, and real NVDA call alternatives with atomic revisions and SQLite
  reload in a temporary database; 0 orders.)*
- [x] Real option picker, exact-contract metadata/sizing, quotes and Greeks on a
  supported 100-share call/put; label expiry/right/strike and manual exits.
  *(Verified 2026-11-23: `check-phase1-paper.py` observed
  `option_greeks: {status: "observed", market_data_type: "live"}` on NVDA;
  Step 5 resolved `20261224` 140 C `942241638` and P `942243717`, multiplier 100,
  tick `0.01`, sized 4 contracts / $2,000 full premium risk. Step 5 Greeks later
  hit Error 10197 after 15:56 ET.)*
- [x] Opt-in Ideas Gateway journey after the stock-import fix: local NVDA
  import, chart/drawing, Compare, playbook evaluation, both themes/four widths,
  final no-order assertion, and page-error check. Passed Sunday in 58.8 seconds,
  before the later Plans-only option-picker build. No packaged native inference.
- [x] Packaged WKWebView Phase 4/5 smoke in isolation from the user's database.
  *(Verified 2026-11-24 using isolated bundle ID `com.orbit.desktop.smoke` with
  rebuilt PyInstaller sidecar and release `.app`: confirmed `401` auth lockdown,
  authenticated Phase 4/5 routes, fail-closed `409` offline submit, legacy
  `403`, clean WKWebView launch/quit with 0 orphans, and unchanged SHA-256 on
  both real user databases.)*
- [x] Actual `ScannerService` price-alert firing during RTH while Orbit/Gateway
  run. Alert creation alone does not verify firing, nor does watch proximity
  verify the alert scanner.
  *(Verified 2026-11-24 RTH on `SPY` live bars: `1D` fire rule triggered `1`,
  quiet rule stayed `0`, and `1` hit persisted in a temporary SQLite DB.)*
- [x] Preserve explicit gaps in sector/history/RS coverage. The saved Fred
  top-30 snapshot is not a fresh full-universe RS fetch.
  *(Confirmed across the Phase 1 RTH run: IREN 10y ATH `76.87` verified,
  SPY/QQQ/NVDA 10y `partial`, RS top-30-only.)*

## Paper-order experiment, requires explicit authorization

- [ ] Phase 2: observe a partial fill within one multi-share parent, cancel only
  its unfilled remainder, and verify exact surviving protective quantity.
  Follow `phase-2-progress.md`; `not_observed` is not a pass.
  *(2026-11-23 RTH run `O2-ceec429305` returned `parent_partial_fill: not_observed`:
  saw transient 80-share partial fills then filled all 101 shares before cancel
  arrived; stop matched at 101 shares and cleanup verified 0 shares / 0 open
  orders. 2026-11-24 RTH run `O2-5ebba97531` at `11:30:27 ET` filled all 101
  SPY shares instantaneously in ~0.35s: `parent_partial_fill: not_observed`,
  `partial_quantities: []`, `parent_fill_protection: pass` at `101.0`, cleanup
  `0` shares / `0` open orders. Remains open.)*
- [ ] Reconfirm the exact parent-linked graph without explicit OCA fields
  before enabling it. Keep unsupported explicit-OCA modification disabled.

## Implementation gates

- [x] Revision-specific 400 ms human hold → idempotent broker submission with
  fresh send-time identity, quote, guardrail, buying-power and RTH checks.
  *(Implemented 2026-11-23 and verified with fake-broker backend + Playwright
  browser tests.)*
- [x] Submission interruption/reconnect handling with no duplicate orders.
  *(Implemented 2026-11-23 and verified with fake-broker backend + Playwright
  browser tests.)*
- [x] Armed-order guardrail cancellation and truthful disconnected status.
  *(Implemented 2026-11-23 and verified with fake-broker backend + Playwright
  browser tests.)*
- [x] Supported long single-leg option submission; never imply brackets,
  automatic stops, or automatic take-profit for options.
  *(Implemented 2026-11-23 and verified with fake-broker backend + Playwright
  browser tests.)*
- [ ] Final scenarios 5–9 real paper-account acceptance after the required order
  experiments are explicitly authorized.
  *(2026-11-24 `11:31:45 ET` run blocked by IBKR Error `10197: No market data
  during competing live session`; 0 orders placed, 0 leftovers. Rerun once the
  competing IBKR Mobile/Web/TWS session is signed out.)*

On 2026-11-23 and 2026-11-24, the only real paper-order runs were the
authorized Phase 2 `parent-partial` experiments (`not_observed`, both cleaned
up to 0 shares / 0 open orders). Phase 5 Scenarios 5–9 real paper-account
acceptance remains open (blocked 2026-11-24 by Error `10197`; 0 orders placed).
Live trading remains separately prohibited until Phase 10 approval.
