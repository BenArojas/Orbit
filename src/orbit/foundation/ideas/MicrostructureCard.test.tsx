import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import { useFoundationPreferences } from "../preferences";
import { ideasApi } from "./api";
import { MicrostructureCard } from "./MicrostructureCard";

class FakeWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  static instances: FakeWebSocket[] = [];

  url: string;
  readyState = FakeWebSocket.CONNECTING;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }

  send(data: string) {
    this.sent.push(data);
  }

  close() {
    this.readyState = FakeWebSocket.CLOSED;
  }

  emitOpen() {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.();
  }

  emitMessage(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }

  emitClose() {
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.();
  }
}

function renderCard(props: Parameters<typeof MicrostructureCard>[0], client?: QueryClient) {
  const qc = client ?? new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return {
    qc,
    ...render(
      <QueryClientProvider client={qc}>
        <MicrostructureCard {...props} />
      </QueryClientProvider>,
    ),
  };
}

describe("MicrostructureCard lifecycle", () => {
  const originalWs = globalThis.WebSocket;
  let microSpy: MockInstance;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-13T15:15:00Z"));
    FakeWebSocket.instances = [];
    globalThis.WebSocket = FakeWebSocket as unknown as typeof WebSocket;
    useFoundationPreferences.setState({ showLevel2Card: false });
    microSpy = vi.spyOn(ideasApi, "microstructure").mockResolvedValue({
      conid: 101,
      rvol: 1.4,
      today_volume: 140_000,
      avg_tod_volume: 100_000,
      rvol_as_of: "2026-12-13T10:15:00-05:00",
      rvol_sessions: 18,
      spread_cents: 2,
      spread_bps: 2,
      verdict: "tight",
      verdict_label: "Tight & liquid",
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.useRealTimers();
    globalThis.WebSocket = originalWs;
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  });

  it("stays unmounted and opens zero sockets when showLevel2Card is off by default", () => {
    const { container } = renderCard({ conid: 101, symbol: "NVDA", connection: "connected", connectionId: "conn-1" });
    expect(container.firstChild).toBeNull();
    expect(FakeWebSocket.instances).toHaveLength(0);
    expect(microSpy).not.toHaveBeenCalled();
  });

  it("renders depth, updates entry locally without extra RVOL reads, handles 5s staleness and 317 reset", async () => {
    useFoundationPreferences.setState({ showLevel2Card: true });
    const { rerender, qc } = renderCard({
      conid: 101, symbol: "NVDA", connection: "connected", connectionId: "conn-1",
      entry: { price: 100.0, direction: "long" },
    });

    await act(async () => { await Promise.resolve(); });
    expect(FakeWebSocket.instances).toHaveLength(1);
    const ws = FakeWebSocket.instances[0];
    act(() => {
      ws.emitOpen();
      ws.emitMessage({
        type: "tws_quote", conid: 101, bid: 99.96, ask: 99.98, entitlement: "live",
        received_at: new Date().toISOString(), freshness: "fresh", entry_data_eligible: true,
      });
      ws.emitMessage({
        type: "tws_depth_update", conid: 101, connection_id: "conn-1", sequence: 1,
        observed_at: new Date().toISOString(), depth_status: "ready", entitlement: "live", is_smart_depth: true,
        bids: [{ price: 99.96, size: 450, market_maker: "NSDQ" }],
        asks: [{ price: 99.98, size: 260, market_maker: "ARCA" }, { price: 100.0, size: 1200, market_maker: "BATS" }],
      });
    });

    expect(screen.getByText("SMART depth")).toBeInTheDocument();
    expect(screen.getByText("1,200 offered here")).toBeInTheDocument();
    expect(screen.getByText("1.4×")).toBeInTheDocument();
    expect(microSpy).toHaveBeenCalledTimes(1);

    // Changing entry updates locally with zero extra RVOL reads and zero socket reconnects.
    rerender(
      <QueryClientProvider client={qc}>
        <MicrostructureCard conid={101} symbol="NVDA" connection="connected" connectionId="conn-1"
          entry={{ price: 99.97, direction: "long" }} />
      </QueryClientProvider>,
    );
    expect(screen.getByText("No displayed order at this price")).toBeInTheDocument();
    expect(microSpy).toHaveBeenCalledTimes(1);
    expect(FakeWebSocket.instances).toHaveLength(1);

    // After 6 seconds without depth updates, transitions to "No recent depth" while keeping fresh quote.
    act(() => {
      vi.advanceTimersByTime(6_000);
      ws.emitMessage({
        type: "tws_quote", conid: 101, bid: 99.96, ask: 99.98, entitlement: "live",
        received_at: new Date().toISOString(), freshness: "fresh", entry_data_eligible: true,
      });
    });
    expect(screen.getAllByText("No recent depth").length).toBeGreaterThan(0);

    // 317 reset clears book and rebuilds on next valid update.
    act(() => {
      ws.emitMessage({
        type: "tws_depth_update", conid: 101, connection_id: "conn-1", sequence: 2,
        observed_at: null, depth_status: "reset", error_code: 317, entitlement: "live",
        is_smart_depth: true, bids: [], asks: [],
      });
    });
    expect(screen.getAllByText("Depth reset").length).toBeGreaterThan(0);

    // Late old-session frame is ignored.
    act(() => {
      ws.emitMessage({
        type: "tws_depth_update", conid: 101, connection_id: "conn-OLD", sequence: 99,
        observed_at: new Date().toISOString(), depth_status: "ready", entitlement: "live",
        is_smart_depth: true, bids: [{ price: 50.0, size: 9999 }], asks: [],
      });
    });
    expect(screen.queryByText("9,999")).not.toBeInTheDocument();
  });

  it("clears synchronously on visibility hide or symbol change and does not reconnect-loop on denial", async () => {
    useFoundationPreferences.setState({ showLevel2Card: true });
    const { rerender, qc, unmount } = renderCard({
      conid: 101, symbol: "NVDA", connection: "connected", connectionId: "conn-1",
    });
    await act(async () => { await Promise.resolve(); });
    const ws1 = FakeWebSocket.instances[0];
    act(() => {
      ws1.emitOpen();
      ws1.emitMessage({
        type: "tws_depth_update", conid: 101, connection_id: "conn-1", sequence: 1,
        observed_at: new Date().toISOString(), depth_status: "ready", entitlement: "live",
        is_smart_depth: true, bids: [{ price: 99.96, size: 450 }], asks: [{ price: 99.98, size: 260 }],
      });
    });
    expect(screen.getByText("450")).toBeInTheDocument();

    // Symbol change clears old depth synchronously and unsubscribes old conid.
    rerender(
      <QueryClientProvider client={qc}>
        <MicrostructureCard conid={202} symbol="MSFT" connection="connected" connectionId="conn-1" />
      </QueryClientProvider>,
    );
    expect(screen.queryByText("450")).not.toBeInTheDocument();
    expect(ws1.sent.some((m) => m.includes('"unsubscribe"') && m.includes("101"))).toBe(true);

    // Hide document clears and closes socket.
    await act(async () => { await Promise.resolve(); });
    const ws2 = FakeWebSocket.instances[1];
    act(() => { ws2.emitOpen(); });
    act(() => {
      Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(ws2.readyState).toBe(FakeWebSocket.CLOSED);

    // Show document again -> subscribes, receives terminal entitlement denial -> no reconnect loop on close.
    act(() => {
      Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await act(async () => { await Promise.resolve(); });
    const ws3 = FakeWebSocket.instances[2];
    act(() => {
      ws3.emitOpen();
      ws3.emitMessage({
        type: "tws_depth_update", conid: 202, connection_id: "conn-1", sequence: 1,
        observed_at: null, depth_status: "unavailable", error_code: 10092, entitlement: "unavailable",
        unavailable_reason: "IBKR does not support market depth for this contract.",
        is_smart_depth: true, bids: [], asks: [],
      });
      ws3.emitClose();
      vi.advanceTimersByTime(10_000);
    });
    expect(FakeWebSocket.instances).toHaveLength(3); // no reconnect loop after denial
    expect(screen.getByRole("status")).toHaveTextContent("IBKR does not support market depth for this contract.");

    unmount();
    qc.clear();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("expires a replay at the original deadline even if the same frame arrives twice", async () => {
    useFoundationPreferences.setState({ showLevel2Card: true });
    renderCard({ conid: 101, symbol: "NVDA", connection: "connected", connectionId: "conn-1" });
    await act(async () => { await Promise.resolve(); });
    const socket = FakeWebSocket.instances[0];
    const frame = {
      type: "tws_depth_update", conid: 101, connection_id: "conn-1", sequence: 5,
      observed_at: new Date(Date.now() - 4900).toISOString(), depth_status: "ready", entitlement: "live",
      is_smart_depth: true, bids: [{ price: 99, size: 404 }], asks: [],
    };
    act(() => { socket.emitOpen(); socket.emitMessage(frame); });
    expect(screen.getByText("404")).toBeVisible();
    act(() => {
      vi.advanceTimersByTime(99);
      socket.emitMessage({ ...frame, observed_at: new Date().toISOString() });
    });
    expect(screen.getByText("404")).toBeVisible();
    act(() => { vi.advanceTimersByTime(1); });
    expect(screen.queryByText("404")).toBeNull();
  });

  it("performs bounded reconnects on transport loss while visible and stops after max attempts", async () => {
    useFoundationPreferences.setState({ showLevel2Card: true });
    const { unmount, qc } = renderCard({
      conid: 101, symbol: "NVDA", connection: "connected", connectionId: "conn-1",
    });
    await act(async () => { await Promise.resolve(); });
    expect(FakeWebSocket.instances).toHaveLength(1);

    for (const delay of [1_000, 2_000, 4_000, 8_000]) {
      act(() => {
        const current = FakeWebSocket.instances[FakeWebSocket.instances.length - 1];
        current.emitOpen();
        current.emitMessage({ type: "tws_quote", conid: 101, bid: 99.96, ask: 99.98,
          entitlement: "live", received_at: new Date().toISOString(), freshness: "fresh" });
        current.emitClose();
        vi.advanceTimersByTime(delay);
      });
      await act(async () => { await Promise.resolve(); });
    }
    // Initial attempt + 3 bounded retries = 4 sockets total, never looping forever.
    expect(FakeWebSocket.instances).toHaveLength(4);
    unmount();
    qc.clear();
    expect(vi.getTimerCount()).toBe(0);
  });
});
