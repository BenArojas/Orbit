import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { expect, it, vi } from "vitest";
import { GatewayStatusPill } from "./GatewayStatusPill";
import { useSidecar } from "@/hooks/useSidecar";
import { brokerApi } from "@/services/brokerConnectionApi";

vi.mock("@/hooks/useSidecar", () => ({ useSidecar: vi.fn() }));
vi.mock("@/services/brokerConnectionApi", () => ({
  brokerApi: { status: vi.fn(), connect: vi.fn(), disconnect: vi.fn() },
}));

it("blocks connect on backend failure, then reports a failed paper connection without legacy setup", async () => {
  vi.mocked(useSidecar).mockReturnValue({ status: "error", error: "Orbit backend could not start." });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = () => <QueryClientProvider client={client}><GatewayStatusPill /></QueryClientProvider>;
  const { rerender, unmount } = render(view());
  fireEvent.click(screen.getByRole("button", { name: /IBKR/ }));
  expect(screen.getByRole("button", { name: "Connect" })).toBeDisabled();
  expect(screen.getByRole("alert")).toHaveTextContent("Orbit backend could not start.");
  expect(screen.queryByText(/Client Portal|Set Up Gateway/)).not.toBeInTheDocument();
  expect(screen.getAllByRole("option").map(option => option.textContent)).toEqual([
    "IB Gateway paper (4002)", "TWS paper (7497)",
  ]);
  const disconnected = {
    connected: false, adapter_state: "disconnected", kill_switch_active: false,
    reconciliation_summary: { position_count: 0, open_order_count: 0, unmanaged_order_count: 0 },
    api_server_available: true,
  } as const;
  vi.mocked(brokerApi.status).mockResolvedValue(disconnected);
  vi.mocked(brokerApi.connect).mockResolvedValue({ ...disconnected, adapter_state: "error" });
  vi.mocked(useSidecar).mockReturnValue({ status: "ready", error: null });
  rerender(view());
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not connect to IB Gateway / TWS on port 4002");
  expect(brokerApi.connect).toHaveBeenCalledWith(4002);
  unmount();
  client.clear();
});
