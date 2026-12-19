import { act, cleanup, renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { parallaxApi, type RSLeadersResponse } from "@/modules/parallax/api";
import { analysisKey } from "./api";
import { useAutomaticPublishedLeadersRefresh } from "./usePublishedLeadersRefresh";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

it("retires a list that ages out while Ideas stays open, even with the same revision", async () => {
  vi.useFakeTimers();
  const client = new QueryClient({ defaultOptions: { queries: { gcTime: Infinity } } });
  const key = ["ideas", "candidates"];
  const rs: RSLeadersResponse = {
    status: "available", freshness: "unknown", source_revision: "revision", source_published_at: null,
    fetched_at: null, evidence_session: null, eligible_count: 0, items: [], issues: [],
  };
  client.setQueryData(key, { rs, items: [], watchlists: [] });
  client.setQueryData(analysisKey, {});
  const refresh = vi.spyOn(parallaxApi, "refreshRSLeaders").mockResolvedValueOnce(rs)
    .mockResolvedValue({ ...rs, status: "stale", freshness: "stale" });
  const wrapper = ({ children }: { children: ReactNode }) =>
    <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const hook = renderHook((enabled) => useAutomaticPublishedLeadersRefresh(enabled),
    { wrapper, initialProps: true });
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(refresh).toHaveBeenCalledWith(undefined, true);
  expect(client.getQueryState(key)?.isInvalidated).toBe(false);
  await act(() => vi.advanceTimersByTimeAsync(900_000));
  expect(client.getQueryState(key)?.isInvalidated).toBe(true);
  expect(client.getQueryState(analysisKey)?.isInvalidated).toBe(true);
  hook.rerender(false);
  await act(() => vi.advanceTimersByTimeAsync(900_000));
  expect(refresh).toHaveBeenCalledTimes(2);
  hook.unmount();
  client.clear();
});
