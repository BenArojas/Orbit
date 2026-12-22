import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, useNavigate } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { readAccountStatus } from "@/services/accountStatus";
import type { BrokerStatus } from "@/types/brokerConnection";
import { PaperWorkspaceNotice } from "../components/PaperWorkspaceNotice";
import { useAccountStatus } from "./useAccountStatus";
import { useLiveSnapshot } from "./useLiveSnapshot";
import { liveApi, type LiveSnapshot } from "./api";

vi.mock("@/services/accountStatus", () => ({ readAccountStatus: vi.fn() }));
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); vi.clearAllMocks(); });

it("does not declare account data unavailable during the initial broker check", () => {
  render(<MemoryRouter><PaperWorkspaceNotice connection={undefined} statusUnavailable={false}
    snapshot={undefined} /></MemoryRouter>);
  expect(screen.getByText(/Checking IBKR connection/)).toBeVisible();
  expect(screen.queryByText(/Account data unavailable/)).toBeNull();
});

function Status({ id }: { id?: string }) {
  const navigate = useNavigate();
  const connection = { connected: !!id, connection_id: id, account_mode: "paper" } as BrokerStatus;
  const result = useAccountStatus(connection);
  return <>
    <button onClick={() => navigate("/live")}>Live</button>
    <button onClick={() => navigate("/ideas")}>Ideas</button>
    <PaperWorkspaceNotice connection={connection} statusUnavailable={false} {...result} />
  </>;
}

it("ages a quiet account snapshot even without a new broker render", async () => {
  vi.useFakeTimers();
  const connection = { connected: true, account_mode: "paper" } as BrokerStatus;
  const view = render(<MemoryRouter><PaperWorkspaceNotice connection={connection} statusUnavailable={false}
    snapshot={{ checked_at: new Date().toISOString(), account_summary: { freshness: "fresh" } }} /></MemoryRouter>);
  expect(screen.getByText(/Account snapshot checked/)).toBeVisible();
  await act(() => vi.advanceTimersByTimeAsync(15001));
  expect(screen.getByText(/Cached account snapshot/)).toBeVisible();
  view.unmount();
});

it("refreshes metadata outside Live and isolates new connections", async () => {
  vi.useFakeTimers();
  const client = new QueryClient();
  const read = vi.mocked(readAccountStatus);
  read.mockImplementation(async () => ({ checked_at: new Date().toISOString(), account_summary: { freshness: "fresh" } }));
  const tree = (id?: string) => <QueryClientProvider client={client}>
    <MemoryRouter initialEntries={["/ideas"]}><Status id={id} /></MemoryRouter>
  </QueryClientProvider>;
  const mounted = render(tree());
  expect(read).not.toHaveBeenCalled();
  mounted.rerender(tree("a"));
  expect(screen.getByText("Checking account data…")).toBeVisible();
  await act(() => vi.advanceTimersByTimeAsync(10020));
  expect(read).toHaveBeenCalledTimes(2);
  expect(screen.getByText(/Account snapshot checked/)).toBeVisible();
  act(() => screen.getByText("Live").click());
  await act(() => vi.advanceTimersByTimeAsync(20000));
  expect(read).toHaveBeenCalledTimes(2);
  act(() => screen.getByText("Ideas").click());
  expect(read).toHaveBeenCalledTimes(3);
  mounted.rerender(tree("b"));
  expect(read).toHaveBeenLastCalledWith("b", expect.anything());
  expect(screen.queryByText(/Account snapshot checked/)).toBeNull();
  mounted.unmount();
  client.clear();
});

function LiveRead() {
  useLiveSnapshot("a");
  return <Status id="a" />;
}

it("uses Live as the only polling owner and marks a failed refresh as cached", async () => {
  vi.useFakeTimers();
  const client = new QueryClient();
  const read = vi.spyOn(liveApi, "snapshot").mockResolvedValueOnce({
    connected: true, checked_at: new Date().toISOString(), account_summary: { freshness: "fresh" },
  } as LiveSnapshot).mockRejectedValue(new Error("offline"));
  const mounted = render(<QueryClientProvider client={client}>
    <MemoryRouter initialEntries={["/live"]}><LiveRead /></MemoryRouter>
  </QueryClientProvider>);
  await act(() => vi.advanceTimersByTimeAsync(100));
  expect(screen.getByText(/Account snapshot checked/)).toBeVisible();
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(screen.getByText(/Cached account snapshot/)).toBeVisible();
  expect(read).toHaveBeenCalledTimes(2);
  expect(readAccountStatus).not.toHaveBeenCalled();
  mounted.unmount();
  client.clear();
});
