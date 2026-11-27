# Phase 2: engine and paper order evidence

Status: **implementation in progress; phase acceptance is not complete** (2026-11-14).
The owner authorized Phase 2 and paper-order experiments after verifying paper
identity. Phase 3 is not authorized by this work.

## Implemented

- Authenticated `/engine` API: persistent drafts, explicitly accepted immutable
  revisions, revision checks, decimal/tick-aware sizing, and package previews.
  The approved $500 / ($18.90 - $18.05) fixture yields 588 shares / $499.80.
- Migration 4 adds plan/revision, account-binding, order-reference, trade/event,
  and cooldown tables through the existing backup/rehearsal/atomic migration path.
  Only temporary databases have been migrated during this work.
- Entry preflight checks paper identity, account binding, fresh quotes (D54),
  spread, chase limits, risk, freshly observed buying power, RTH/early closes,
  expiry, existing positions, daily realized losses, and persisted cooldowns.
- Executions reconcile by registered order reference, account binding, conid,
  and execution ID. Commissions are joined once; unknown data blocks new risk.
  Unrelated fills stay unmatched; unaccounted current-day activity blocks new
  risk rather than understating daily loss. Closed losing trades contribute their net loss
  including fees; winning trades do not offset that accumulated loss.
- Long single-leg option sizing uses full premium × 100, with no bracket legs.
- Completed daily/native-weekly indicators, session VWAP, the five playbook rule
  evaluations and editable D59 parameters, and aligned stock/market/sector/peer
  Compare calculations. Missing history/RS/news evidence remains unavailable.

No Phase 2 endpoint submits, modifies, or cancels orders. The new engine's preview
is not authorization to trade. Phase 5 must wire human-confirmed submission and
rerun guards at the send boundary. Existing legacy execution behavior is not
silently converted to the new engine.

## Broker experiment result

Runnable experiment: `scripts/check-phase2-paper.py`. Sanitized receipts are in
[paper-evidence/phase2-orders.jsonl](paper-evidence/phase2-orders.jsonl).
Every connected run checked port 4002 plus exactly one DU-format account.
No pre-existing SPY position or order was present; only experiment orders were
changed. Completed runs verified no remaining test shares/orders.

| Check | Observed result |
|---|---|
| Explicit OCA fields on stop modification | Error **10326**, including canceled-status transitions. Unsupported; do not ship this modification path. |
| Parent-linked bracket without explicit OCA group | Stop-limit parent, attached GTC limit target and GTC protective stop accepted. |
| Tighten / widen / stop-to-entry | Acknowledged on the parent-linked bracket; subsequent broker read retained linkage. |
| Target fill | Filled and canceled the sibling stop. |
| Pending and filled reconnect | Order identity and filled-position protection recovered. |
| Unfilled cancellation / GTD expiry | Accepted; expiry acknowledgment varied and required a bounded wait. |
| Partially filled package | One lot filled, another remained pending. Canceling the pending lot preserved the filled lot's stop. |
| Filled GTD parent's expiry | GTC protection remained after the entry's expiry. |
| Short broker time condition | Market exit filled; remaining sibling exits canceled. |
| Exact 15:55 ET exit, API disconnected | On 2026-11-13, broker execution time was **20:55:00 UTC / 15:55:00 ET**. Reconnect at 15:55:05 found zero test shares and zero active test orders. |

The supported candidate graph has one independent parent per target lot. Every
child references that parent; do not assign explicit `ocaGroup`/`ocaType` fields.
Stage parent/target/stop with `transmit=False`, then transmit the final child of
**that parent**. Swing protection is GTC and independent of entry expiry.
Intraday packages use a broker time-conditioned MKT child; MOC is not substituted.
A 15:55 execution in one test does not guarantee a precise future fill time.

## Open acceptance evidence

1. A partial fill **inside one multi-share parent** has not been verified.
   - **2026-11-14:** The 101-share experiment was not executed because automatic
     approval review hit its usage limit; regular hours subsequently ended.
   - **2026-11-23 RTH run (`O2-ceec429305`, 15:53:25 ET, before 15:55 cutoff):**
     the 101-share SPY bracket was accepted (`parent_partial_accepted: pass`)
     and saw transient partial fills (`partial_quantities: [80.0, 80.0, 80.0]`),
     but filled all `101.0` shares before the remainder cancel arrived
     (`parent_partial_fill: not_observed`, **NOT a pass**). Full-fill protection
     matched (`parent_fill_protection: pass`, `stop_quantity: 101.0`), and
     `cleanup` verified `0` remaining test shares and `0` active test orders.
     Sanitized receipt appended to
     [paper-evidence/phase2-orders.jsonl](paper-evidence/phase2-orders.jsonl).
   - **2026-11-24 RTH run (`O2-5ebba97531`, 11:30:27 ET):** all `101.0` SPY
     shares filled instantaneously (`parent_partial_fill: not_observed`,
     `partial_quantities: []`, `parent_fill_protection: pass` at `101.0`,
     cleanup `0` shares / `0` open orders; sanitized receipt appended to
     [paper-evidence/phase2-orders.jsonl](paper-evidence/phase2-orders.jsonl)).
     SPY's deep RTH liquidity prevents observing a partial fill with a crossing
     stop-limit.
   - **2026-11-24 adapted RTH runs (`12:13–12:14 ET`, runs `O2-d4f909d3b3`,
     `O2-94e7df8445`, `O2-9a1cbaf4bc`, `O2-3ad2be9684`):** tested across `SPY`
     (`180` shares, unfilled/canceled), `IWM` (`500` shares, partials
     `440 -> 460 -> 500`), `DIA` (`180` shares, partials `80 -> 120 -> 180`),
     and `GLD` (`140` shares, partials `59 -> 140`). IBKR dynamically scaled
     child stop/target quantities on intermediate partial fills, but its paper
     matching engine finished tranches in 3–25 ms before `PendingCancel` landed
     (`code 10148`, already filled), leaving terminal partial-cancel
     `parent_partial_fill: not_observed` (**NOT a pass**). Cleanup verified `0`
     shares / `0` open orders on every symbol; sanitized receipts appended to
     [paper-evidence/phase2-orders.jsonl](paper-evidence/phase2-orders.jsonl).
   - **2026-11-27 RTH adapted attempt (`~10:45 ET`, thin-stock passive limit):**
     probing unheld candidates found `DKNG` (ask `$18.03`, displayed ask size
     `400`) and `CHWY` (ask `$20.27`, ask size `400`). An `800`-share `BUY
     LMT` parent was placed on `CHWY` at the exact inside ask (parent-linked
     GTC target/stop children, no explicit OCA fields). `cancelOrder` was sent
     immediately at the first `200`-share partial, but the paper matching
     engine continued filling through `PendingCancel` (`200 → 500 → 700 →
     800` filled) to a full fill; the child stop dynamically scaled to each
     tranche and ended `PreSubmitted` at `800` vs `800` filled. Terminal
     partial cancel did **not** occur (`parent_partial_fill: not_observed`,
     **NOT a pass**). Cleanup market-sold all `800` shares; final state `0`
     test shares / `0` open orders, baseline holdings unchanged.
   - **Conclusion across all attempts:** IBKR's paper matching engine fills a
     marketable or at-inside-quote parent in 3–25 ms tranches faster than
     `PendingCancel` can land, even on thinner displayed books. The
     runtime-safety complement is implemented instead:
     `LiveTradeService.cancel_remainder()` now re-verifies surviving child
     stop quantity against the filled position after canceling an unfilled
     entry remainder (recording `protection_status` and surfacing an explicit
     `protection_warning` in Live on any mismatch), and market exits now
     register their `:exit` order reference before send so Orbit-owned exit
     fills reconcile instead of lingering as unmatched executions. A terminal
     paper partial-cancel remains `not_observed`; a live-account spike would
     be needed to observe it against real liquidity.
   - This remains open for RTH verification and is distinct from the successful
     partial-package test. Do not infer single-parent partial protection or
     cancellation behavior from it; a future RTH run may need a passive limit
     or less-liquid setup if SPY fills instantaneously.

Read-only engine checks:

- **2026-11-14 (after hours):** The reopened Gateway passed the read-only engine
  check with exactly one DU paper account. The historical close supplied a draft
  reference. The preview sized five shares and blocked entry on quote quality
  and regular hours. Buying power passed the freshness and currency checks.
  Analysis used 752 completed daily and 157 weekly SPY bars and returned all
  four SPY/QQQ comparison periods. The diagnostic made zero order calls. See the
  [engine receipt](paper-evidence/phase2-engine.json).
- **2026-11-23 RTH (`15:53:52 ET`, `order_calls: 0`):** `check-phase2-engine.py`
  returned `eligible: true`, `quantity: 5`, `blocks: []`, 750 completed daily
  and 156 weekly SPY bars, 10/11 indicators (one warm-up/source gap preserved),
  and all four 1M/3M/6M/1Y SPY/QQQ comparison periods.

Run the read-only engine check with Orbit closed:

```bash
backend/.venv/bin/python scripts/check-phase2-engine.py
```

During a regular session, with Orbit closed and the same approved paper scope:

```bash
backend/.venv/bin/python scripts/check-phase2-paper.py --confirm-paper-orders --scenario parent-partial --output docs/design/2026-11-12-plan-agent/paper-evidence/phase2-orders.jsonl
```

The explicit `parent-partial` scenario caps the position at 101 SPY shares and
closes only its own test position. Other scenarios retain their smaller cap.
A `not_observed` result is not proof of partial-fill safety.

## Local validation (2026-11-14)

- Full backend suite: **498 passed** (existing pandas-ta/Starlette deprecations).
- Subsequent targeted engine gate: **14 passed**, including the added early-close
  package check. No second full-suite run was needed for those isolated changes.
- Full frontend suite: **190 passed**.
- Frontend production build, policy drift, and `git diff --check`: passed.
- Isolated native-sidecar diagnostic: both launches passed HTTP/WebSocket
  authentication, origin checks, credential rotation, and legacy-route lockdown.
- Public API regressions cover decimal sizing, options premium risk, stale
  revisions, account binding, quote/buying-power gates, restart recovery,
  commission deduplication, cooldowns, and unknown evidence.
- Analysis fixtures cover hand-calculated indicator values, warm-up refusal,
  completed-bar filtering, date-aligned Compare, and unavailable playbook sources.
- No claim of native desktop verification, packaged-release verification, or
  single-parent partial-fill safety follows from these local checks.
