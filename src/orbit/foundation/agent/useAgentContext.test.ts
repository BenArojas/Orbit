import { cleanup, renderHook, act } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { RegisteredReview, ReviewSnapshot } from "@/types/agentReview";
import { useAgentContext } from "./useAgentContext";

afterEach(cleanup);

it("limits ordinary workspace data to a valid ticker and honors exclusion", () => {
  const { result, rerender } = renderHook((ticker: string) => useAgentContext(undefined, undefined, ticker, undefined),
    { initialProps: "brk.b" });
  expect(result.current.workspace).toEqual({ symbol: "BRK.B" });
  act(result.current.excludeTicker);
  rerender("NVDA");
  expect(result.current.workspace).toBeUndefined();
  act(result.current.includeTicker);
  expect(result.current.workspace).toEqual({ symbol: "NVDA" });
  for (const symbol of ["DU123456", "U123456", "AAPL $450", "Contract 100", ""]) {
    rerender(symbol);
    expect(result.current.workspace).toBeUndefined();
  }
});

it("keeps reviews and draft feedback out of ordinary symbol chat", () => {
  const chart: RegisteredReview = {
    id: "review", label: "AAPL", identity: "one", selection: { kind: "chart", conid: 20 },
  };
  const snapshot: ReviewSnapshot = {
    label: "AAPL", status: "ready", findings: [], observed_at: null, valid_until: null, review_id: "current",
  };
  const { result, rerender } = renderHook((target: RegisteredReview) =>
    useAgentContext(target, snapshot, "AAPL", undefined), { initialProps: chart as RegisteredReview });
  expect(result.current.workspace).toBeUndefined();
  expect(result.current.summary).toContain("Chart");
  rerender({ id: "draft", identity: "two", label: "AAPL", findings: [] });
  expect(result.current.local).toBe(true);
  expect(result.current.workspace).toBeUndefined();
});
