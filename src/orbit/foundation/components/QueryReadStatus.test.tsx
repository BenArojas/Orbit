import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { parallaxApi } from "@/modules/parallax/api";
import { chartPlanDrafts } from "@/services/chartPlanDrafts";
import { scenariosApi } from "@/services/scenariosApi";
import { Alerts } from "../ideas/Alerts";
import { Playbooks } from "../ideas/Playbooks";
import { errorText, ideasApi, playbookNames, type Playbooks as Settings } from "../ideas/api";
import { planError, plansApi } from "../plans/api";
import Plans from "../screens/Plans";

const failure = new TypeError("Failed to fetch");
afterEach(() => { vi.restoreAllMocks(); });

function mount(content: React.ReactNode, client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(<QueryClientProvider client={client}><MemoryRouter>{content}</MemoryRouter></QueryClientProvider>);
}

it("shows independent alert errors and retries only the selected query", async () => {
  const rules = vi.spyOn(parallaxApi, "getTriggerRules").mockRejectedValueOnce(failure).mockResolvedValue([]);
  const hits = vi.spyOn(parallaxApi, "getTriggerHits").mockRejectedValue(failure);
  mount(<Alerts connection="disconnected" open={vi.fn()} />);
  expect(screen.getByText("Loading rules…")).toBeVisible();
  expect(screen.queryByText(/saved rules and recent hits are available/i)).toBeNull();
  fireEvent.click(await screen.findByRole("button", { name: "Retry rules" }));
  expect(await screen.findByText(/Use the bell/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Retry hits" })).toBeVisible();
  expect(rules).toHaveBeenCalledTimes(2);
  expect(hits).toHaveBeenCalledTimes(1);
  expect(screen.queryByText(/Failed to fetch/)).toBeNull();
});

it("retains alert data and signals a failed refresh", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["ideas", "alerts", "hits"], []);
  vi.spyOn(parallaxApi, "getTriggerRules").mockResolvedValue([]);
  vi.spyOn(parallaxApi, "getTriggerHits").mockRejectedValue(failure);
  mount(<Alerts connection="connected" open={vi.fn()} />, client);
  expect(await screen.findByText(/Couldn’t refresh hits/)).toBeVisible();
  expect(screen.getByText("No recent hits.")).toBeVisible();
});

it("restores the playbook editor after retry", async () => {
  const settings = Object.fromEntries(Object.keys(playbookNames).map(id => [id, { postures: ["healthy"] }])) as Settings;
  vi.spyOn(ideasApi, "playbooks").mockRejectedValueOnce(failure).mockResolvedValue(settings);
  vi.spyOn(ideasApi, "playbookPresets").mockResolvedValue([]);
  mount(<Playbooks />);
  fireEvent.click(await screen.findByRole("button", { name: "Retry playbooks" }));
  await waitFor(() => expect(screen.getByText("Your playbooks")).toBeVisible());
});

it("only shows the empty plan state after a successful retry", async () => {
  vi.spyOn(plansApi, "list").mockRejectedValueOnce(failure).mockResolvedValue({ items: [] });
  vi.spyOn(chartPlanDrafts, "list").mockResolvedValue({ items: [] });
  vi.spyOn(scenariosApi, "list").mockResolvedValue({ items: [] });
  mount(<Plans />);
  const retry = await screen.findByRole("button", { name: "Retry plans" });
  expect(screen.queryByText("No plans yet")).toBeNull();
  fireEvent.click(retry);
  expect(await screen.findByText("No plans yet")).toBeVisible();
});

it("uses recovery copy for network errors and preserves specific validation errors", () => {
  for (const formatter of [errorText, planError]) {
    expect(formatter(failure)).toContain("data service");
    expect(formatter(new Error("Load failed"))).toContain("data service");
    expect(formatter(new Error("Missing stop"))).toBe("Missing stop");
  }
});
