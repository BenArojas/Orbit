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

- [ ] Fresh live or streaming-delayed bid/ask during RTH; verify the displayed
  type/time and that stale/frozen/unknown quotes remain blocked.
- [ ] Real watch-price snapshots: waiting, near reference, at entry, past limit,
  Gateway loss/recovery, and no stale success after a failed refresh.
- [ ] Stock drafting and ticker identity, contract tick validation, shared risk
  across three manually authored alternatives, accepted revisions, and reload.
- [ ] Real option picker, exact-contract metadata/sizing, quotes and Greeks on a
  supported 100-share call/put; label expiry/right/strike and manual exits.
  Picker behavior passes with fixtures, not yet with real option-chain data.
- [x] Opt-in Ideas Gateway journey after the stock-import fix: local NVDA
  import, chart/drawing, Compare, playbook evaluation, both themes/four widths,
  final no-order assertion, and page-error check. Passed Sunday in 58.8 seconds,
  before the later Plans-only option-picker build. No packaged native inference.
- [ ] Packaged WKWebView Phase 4/5 smoke in isolation from the user's database.
- [ ] Actual price-alert firing while Orbit/Gateway run. Alert creation alone
  does not verify firing, nor does watch proximity verify the alert scanner.
- [ ] Preserve explicit gaps in sector/history/RS coverage. The saved Fred
  top-30 snapshot is not a fresh full-universe RS fetch.

## Paper-order experiment, requires explicit authorization

- [ ] Phase 2: observe a partial fill within one multi-share parent, cancel only
  its unfilled remainder, and verify exact surviving protective quantity.
  Follow `phase-2-progress.md`; `not_observed` is not a pass.
- [ ] Reconfirm the exact parent-linked graph without explicit OCA fields
  before enabling it. Keep unsupported explicit-OCA modification disabled.

## Implementation gates, not yet test-ready

- [ ] Revision-specific human hold → idempotent broker submission with fresh
  send-time identity, quote, guardrail, buying-power and RTH checks.
- [ ] Submission interruption/reconnect handling with no duplicate orders.
- [ ] Armed-order guardrail cancellation and truthful disconnected status.
- [ ] Supported long single-leg submission; never imply
  brackets, automatic stops, or automatic take-profit for options.
- [ ] Final scenarios 5–9 paper acceptance after these paths exist and the
  required order experiments are explicitly authorized.

No actual paper orders were sent during the Sunday continuation. Live trading
remains separately prohibited until Phase 10 approval.
