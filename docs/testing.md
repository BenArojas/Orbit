# Testing Policy

Orbit tests important product promises, not every file, layer, or technology.
The default for a tracer-bullet slice is zero new tests.

## Critical Promises

1. Unsafe trades cannot happen.
2. Secrets and private data stay only in approved locations.
3. Stored data is not lost or corrupted.
4. Main user workflows work from start to finish.
5. External failures stop safely and visibly.

## Connected Paper acceptance

- Open a standalone chart and a filtered scanner row. Verify that review uses completed bars from the current connection, contract and interval. A filtered row must stay ineligible for comparisons and alert proposals.
- Watch a 25-symbol scan through a chart visit longer than one minute. Confirm that expired evidence is rechecked, partial results stay labeled and empty polls cannot extend a quote's lifetime. Weekly bars derived from daily history must consume no additional broker history slots.
- At the open, compare the first time label in 1D and Fit Chart, then watch the next minute form. Confirm that account timestamps advance and missing P&L stays neutral until a value arrives.

## Decision Rule

Before adding a test:

1. Name the critical promise the change can break.
2. Find whether an existing public-workflow test already protects it.
3. If no critical promise is affected, use type checking, build, or manual smoke.
4. If the promise is already covered, run that focused test; do not add another.
5. If it is uncovered, add one test at the highest practical public boundary.

Using an API, database, stream, or provider does not automatically require a
test. A serious or repeated regression gets one focused regression test; a
low-risk one-off bug may use manual verification.

## Budget

- Normal maximum: one new test per slice.
- Two are allowed only when success and fail-safe behavior protect distinct
  critical promises.
- Full relevant suites run only at the merge gate.
- Stop after two unsuccessful verification loops and ask for direction.
- Do not test the same behavior separately in service, router, hook, and UI.

## File Control

- Prefer one public-workflow test over several layer-specific unit tests.
- Keep new test files below 300 lines.
- Do not add to a file above 500 lines without removing duplication.
- Parameterize repeated inputs, providers, or error cases.
- Do not add snapshots, mock frameworks, or speculative test matrices.
- Splitting a large file without deleting duplication is not cleanup.
- Existing oversized suites are frozen until a separate cleanup mission is approved.

## Current Coverage Anchors

| Promise | Existing anchors |
|---|---|
| Trading safety | `backend/tests/test_sidecar_boundary.py`, `backend/tests/test_orders_router.py`, `backend/tests/test_phase5_submission.py`, `backend/tests/test_phase6_live.py`, `backend/tests/test_phase10_live_gate.py`, and `src/orbit/foundation/PlanAgentShell.browser.spec.ts` |
| IBKR market data | `backend/tests/test_tws_quote_pool.py` covers split quote ticks and shared subscriptions. `backend/tests/test_execution_assistant_stream.py` covers chart intervals, cleanup and pacing after normal cancellation. `scripts/check-phase1-paper.py` checks real Paper snapshots and option Greeks. |
| Paper discovery | Check that stale leaders remain visible in Leaders but enter scans only through independent IBKR or watchlist membership. Pacing deferrals should clear as capacity returns. Page through the scanner and confirm visible quotes share the six discovery lines while pinned subscriptions remain intact. |
| Paper account freshness | Connect on Ideas before opening Live. Verify the account timestamp advances while staying on Ideas, then switch to Live and back. A disconnected or expired snapshot must never appear current. |
| Agent context, plans and scenarios | `backend/tests/test_agent_review_context.py`, `test_agent_setup_review.py`, `test_agent_plan_review.py` and `SetupComparison.browser.spec.ts` verify explicit explanations, local evidence, scope changes, expiry and read-only behavior. |
| Agent Phase 2D | `backend/.venv/bin/python scripts/bench-agent-phase2d.py` runs synthetic cases offline. Add `--route openai`, `--route openrouter` or `--route vercel` to preview the exact plan without credentials. Paid probes require separate owner approval of the route, case count and budget. Never enable production from benchmark results. |
| Stored-data integrity | `backend/tests/test_db_concurrent_writes.py` |
| Review and migration recovery | `backend/tests/test_review_workflow.py`, `backend/tests/test_db_migrations.py`, and `src/orbit/foundation/review/Review.browser.spec.ts`; fake broker and temporary SQLite only |
| Sidecar/external failure | `backend/tests/test_execution_assistant_connect.py`, `src/lib/sidecarClient.test.ts`, `scripts/check-sidecar-boundary.py` |
| Module entry/main flows | tests beside `src/orbit/` (including `src/orbit/foundation/guide/Guide.browser.spec.ts`, `src/orbit/foundation/ideas/SetupComparison.browser.spec.ts`, `src/orbit/foundation/ideas/domain/setupChallenge.test.ts`, and `src/orbit/foundation/ideas/useSetupChallenge.test.tsx`) and each `src/modules/<module>/` surface |
| Backend trust boundaries | `backend/tests/test_agent_manifest.py`, `backend/tests/test_mcp_readonly.py`, `backend/tests/test_agent_runtime.py`, `backend/tests/test_agent_comparison.py`, `backend/tests/test_comparison_lifetime.py`, `backend/tests/test_agent_challenge.py`, and `backend/tests/test_agent_challenge_provider.py` |

These are discovery pointers, not commands to read or run every listed file.
