import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, expect, it, vi } from "vitest";
import { PaperBrokerConnection } from "./PaperBrokerConnection";
import { useSidecar } from "@/hooks/useSidecar";
import { brokerApi } from "@/services/brokerConnectionApi";
import type { BrokerStatus } from "@/types/brokerConnection";

vi.mock("@/hooks/useSidecar", () => ({ useSidecar: vi.fn() }));
vi.mock("@/services/brokerConnectionApi", () => ({
  brokerApi: { status: vi.fn(), connect: vi.fn(), disconnect: vi.fn() },
}));

const disconnected: BrokerStatus = {
  connected: false, connected_port: null, adapter_state: "disconnected", kill_switch_active: false,
  reconciliation_summary: { position_count: 0, open_order_count: 0, unmanaged_order_count: 0 },
  api_server_available: true,
};

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(useSidecar).mockReturnValue({ status: "ready", error: null });
  vi.mocked(brokerApi.status).mockResolvedValue(disconnected);
});

function renderConnection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = () => <QueryClientProvider client={client}><PaperBrokerConnection /></QueryClientProvider>;
  return render(view());
}

it("shows connection errors inline and retries the selected paper app", async () => {
  vi.mocked(brokerApi.connect).mockResolvedValue({ ...disconnected, adapter_state: "error" });
  renderConnection();
  const connect = screen.getByRole("button", { name: /^Connect$/ });
  await waitFor(() => expect(connect).toBeEnabled());
  expect(screen.getByRole("status")).toHaveTextContent("Disconnected");
  fireEvent.change(screen.getByRole("combobox", { name: "Broker app" }), { target: { value: "7497" } });
  fireEvent.click(connect);
  expect(await screen.findByRole("alert")).toHaveTextContent("TWS is open with API access enabled");
  expect(brokerApi.connect).toHaveBeenCalledWith(7497);
  expect(screen.getByRole("button", { name: "Retry connection" })).toBeEnabled();
  expect(screen.getByText("TWS · Paper API port 7497")).not.toBeVisible();
  fireEvent.click(screen.getByText("Connection details"));
  expect(screen.getByText("TWS · Paper API port 7497")).toBeVisible();
});

it("uses the actual connected port and keeps that app selected after disconnecting", async () => {
  vi.mocked(brokerApi.status).mockResolvedValue({ ...disconnected, adapter_state: "connected", connected: true, connected_port: 7497 });
  vi.mocked(brokerApi.disconnect).mockResolvedValue(disconnected);
  renderConnection();
  const disconnect = await screen.findByRole("button", { name: "Disconnect" });
  expect(screen.getByRole("status")).toHaveTextContent("ConnectedTWS · Paper account");
  fireEvent.click(disconnect);
  const select = await screen.findByRole("combobox", { name: "Broker app" });
  expect(select).toHaveValue("7497");
  expect(brokerApi.disconnect).toHaveBeenCalledTimes(1);
});

it("connects to a live IB Gateway port and displays Live account", async () => {
  vi.mocked(brokerApi.connect).mockResolvedValue({
    ...disconnected, adapter_state: "connected", connected: true, connected_port: 4001, account_mode: "live",
  });
  renderConnection();
  const connect = screen.getByRole("button", { name: /^Connect$/ });
  await waitFor(() => expect(connect).toBeEnabled());
  fireEvent.change(screen.getByRole("combobox", { name: "Broker app" }), { target: { value: "4001" } });
  fireEvent.click(connect);
  expect(await screen.findByRole("button", { name: "Disconnect" })).toBeEnabled();
  expect(brokerApi.connect).toHaveBeenCalledWith(4001);
  expect(screen.getByRole("status")).toHaveTextContent("ConnectedIB Gateway · Live account");
});

it("blocks Connect while Orbit’s backend is unavailable", () => {
  vi.mocked(useSidecar).mockReturnValue({ status: "error", error: "Orbit backend could not start." });
  renderConnection();
  expect(screen.getByRole("button", { name: /^Connect$/ })).toBeDisabled();
  expect(screen.getByRole("alert")).toHaveTextContent("Orbit backend could not start.");
  expect(brokerApi.status).not.toHaveBeenCalled();
});
