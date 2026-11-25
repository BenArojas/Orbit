# Phase 9: Latency run

Phase 9 implementation is in place. Real-paper acceptance is **open**: a successful run of the benchmark can legitimately contain zero latency samples.

## Run it

With the earlier Orbit sidecar closed, start IB Gateway on paper port `4002`. The runner needs `127.0.0.1:8000` and `[::1]:1420` free, Chrome installed, and `backend/.venv` set up. It starts a fresh sidecar with a per-run credential and temporary SQLite database, a fresh Vite preview process, and a fresh Chrome session. It does not open the workspace database. Chrome runs the real built Plans UI and talks directly to the sidecar across origins. The benchmark substitutes only the Tauri IPC call that supplies the launch credential, so these are browser results, not packaged-WebView results.

```sh
npm run build
npx playwright test --config playwright.phase9.config.ts
ORBIT_LATENCY_PARALLEL_READS=1 npx playwright test --config playwright.phase9.config.ts
```

The second command changes **preview only**. It overlaps the quote snapshot request and the account summary request after contract validation and ledger reconciliation. Normal preview and actual submissions keep their original ordering. The benchmark can use `ORBIT_PHASE9_SYMBOL` and `ORBIT_PHASE9_SAMPLES` (default `SPY`, 10 paint samples). The read-only run connects, saves a diagnostic plan in the temporary database, opens Watch Price, reads the manual watch snapshot, and runs three normal previews. It never sends a submission request.

For successful submission samples, get separate approval for the specific paper orders first. Use a quiet, dedicated paper session during regular hours, with fresh eligible quotes and a reconciled ledger. Run `ORBIT_PHASE9_MANUAL=1 npx playwright test --config playwright.phase9.config.ts`. After the diagnostic reads, the headed browser gives the operator up to two minutes to create separate approved plans and use the real hold control. Do not submit the diagnostic watch plan. The runner does not click order, cancellation, or confirmation controls. Any paper orders remain the operator's responsibility; use Orbit to verify broker state and clean up before the run ends.

## Measurements

All distributions use nearest-rank p50 and p95 and include the first observed sample. Count zero means no observation, not zero latency.

- **UI action → sidecar ($<10$ ms hypothesis):** from the end of the trusted hold to authenticated ASGI ingress, excluding the intentional 400 ms hold and including any preflight. For cross-clock comparisons the runner estimates offset with the lowest-round-trip authenticated clock sample and reports half that round trip as timing uncertainty. The CORS probe is a separate read-only fetch with the same header names, not a submit measurement.
- **Sidecar → `placeOrder` ($<5$ ms hypothesis):** same ingress to the first attempted API call; not broker acknowledgement. The response trace reports each fresh-read span, their wall-clock union, and the remainder, which includes request parsing, SQLite, reconciliation, guards, and order construction. Contract metadata can hit a connection-scoped cache; its hook still includes any local override read. Blocked or replayed requests do not yield an API-call sample.
- **Quote tick → screen ($<100$ ms hypothesis):** from the `ib_async` ticker callback to the second animation-frame callback after the React commit. This is a browser paint proxy, not display hardware timing or market-data age. Report priced and unavailable updates separately, and sequence gaps between observed paints. Gaps after the final paint are not observable from the browser. A polling snapshot round trip does not prove tick-to-screen latency.

## Paper Gateway evidence, 2026-11-25

Local macOS, Chrome `158.0.8127.37`, SPY, regular session closed. A separate read-only Gateway probe verified a single `DU` paper account. The benchmark used new processes and temporary databases. Watch Price got no samples in the sequential run. The former polling path's snapshot request took **15,014 ms** and returned unavailable. All three previews were blocked by ineligible quote, unresolved broker records, and closed regular session. No paper submissions were attempted.

| Sequential preview path | Count | p50 (ms) | p95 (ms) | Max (ms) |
|---|---:|---:|---:|---:|
| Complete preview | 3 | 15,158.02 | 15,163.86 | 15,163.86 |
| Contract metadata (warm cache) | 3 | 0.104 | 0.113 | 0.113 |
| Quote snapshot | 3 | 15,004.01 | 15,004.09 | 15,004.09 |
| Fresh account summary | 3 | 148.32 | 149.98 | 149.98 |
| Browser `OPTIONS` on engine routes | 4 | 0.68 | 0.82 | 0.82 |
| CORS clock probe round trip | 10 | 0.50 | 1.20 | 1.20 |

The first clock probe incurred a preflight; the next nine at the same URL did not. Clock calibration uncertainty was **0.30 ms**. Keep Starlette's existing 600-second `max_age`: extending it would not remove a first preflight, and a later request to a distinct plan URL can have a separate cache entry. No successful-submit UI or SQLite/guard timing is inferred from these preview or CORS probes.

The fresh-process parallel run also saw zero quote paints. It saved **146.46 ms** at preview p50, but **all three account summaries expired** before the 15-second quote read finished. The existing buying-power freshness check added `buying_power_stale` on every parallel preview; it had not done so in the sequential run. This is not a valid send-path optimization.

| Parallel preview path | Count | p50 (ms) | p95 (ms) | Max (ms) |
|---|---:|---:|---:|---:|
| Complete preview | 3 | 15,011.57 | 15,020.62 | 15,020.62 |
| Contract metadata (warm cache) | 3 | 0.114 | 0.133 | 0.133 |
| Quote snapshot | 3 | 15,003.26 | 15,004.00 | 15,004.00 |
| Fresh account summary | 3 | 346.89 | 943.39 | 943.39 |
| Browser `OPTIONS` on engine routes | 4 | 0.59 | 0.81 | 0.81 |

## Decisions

- Watch Price no longer automatically polls snapshots. It shares the broker subscription with other readers, discards superseded updates rather than building a backlog, and uses authenticated Fetch/NDJSON. It drops stale data and stops streaming on hide, unwatch, or unmount. Manual refresh stays display only. Live's separate holdings/order/P&L snapshot is not a quote benchmark.
- Submission replay uses the existing `engine_events.event_id` primary-key index (`EXPLAIN QUERY PLAN` confirmed an indexed lookup). No schema change, migration, or recovery procedure is needed.
- A stream callback is not, by itself, proof that both bid and ask are less than five seconds old. The feed can update ticker time for unrelated fields, and the run did not observe an eligible tick. Do not use this display stream in send-time guards. Retain the quote, account, paper-identity, revision, and durable claim checks in their original order for actual sends.
- Repeat all three measurements during regular hours with working market-data permissions and explicit human paper acceptance. The three target hypotheses remain unverified.
