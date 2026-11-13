import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { expect, it, vi } from "vitest";
import { GatewayStatusPill } from "./GatewayStatusPill";
import { useSidecar } from "@/hooks/useSidecar";
import { twsApi } from "@/modules/tws-execution-assistant/api";

vi.mock("@/hooks/useSidecar", () => ({ useSidecar: vi.fn() }));
vi.mock("@/modules/tws-execution-assistant/api", () => ({
  TWS_CONNECT_DEFAULTS: { host: "127.0.0.1", port: 4002, client_id: 1 },
  twsApi: { getStatus: vi.fn(), connect: vi.fn(), disconnect: vi.fn() },
}));

it("blocks connect on backend failure, then reports a failed paper connection without legacy setup", async () => {
  vi.mocked(useSidecar).mockReturnValue({ status: "error", error: "Orbit backend could not start." });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = () => <QueryClientProvider client={client}><GatewayStatusPill /></QueryClientProvider>;
  const { rerender, unmount } = render(view());
  expect(screen.getByRole("alert")).toHaveTextContent("Orbit backend could not start.");
  expect(screen.getByRole("button", { name: "Connect" })).toBeDisabled();
  expect(screen.queryByText(/Client Portal|Set Up Gateway/)).not.toBeInTheDocument();
  expect(screen.getAllByRole("option").map(option => option.textContent)).toEqual([
    "IB Gateway paper (4002)", "TWS paper (7497)",
  ]);
  const disconnected = {
    mode: "none", connected: false, adapter_state: "disconnected", kill_switch_active: false,
    reconciliation_summary: { position_count: 0, open_order_count: 0, unmanaged_order_count: 0 },
    api_server_available: true, day_pnl: null,
  } as const;
  vi.mocked(twsApi.getStatus).mockResolvedValue(disconnected);
  vi.mocked(twsApi.connect).mockResolvedValue({ ...disconnected, adapter_state: "error" });
  vi.mocked(useSidecar).mockReturnValue({ status: "ready", error: null });
  rerender(view());
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not connect to IB Gateway / TWS on port 4002");
  expect(twsApi.connect).toHaveBeenCalledWith({ host: "127.0.0.1", port: 4002, client_id: 1 });
  unmount();
  client.clear();
});
