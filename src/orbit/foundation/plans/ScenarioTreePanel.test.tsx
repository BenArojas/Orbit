import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import type { RegisteredReview } from "@/types/agentReview";
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ScenarioTreePanel } from "./ScenarioTreePanel";
import { scenariosApi } from "@/services/scenariosApi";
import type { ScenarioTreeLiveStatus, ScenarioTreeRecord } from "@/types/scenarios";
import { plansApi, type Plan, type Preview } from "./api";
import { buildScenario, initialScenario } from "./domain/scenarioBuilder";

vi.mock("../ideas/api", () => ({ ideasApi: { candidates: async () => ({ items: [{ conid: 416904, symbol: "SPX" }] }) } }));

vi.mock("@/services/scenariosApi", () => ({
  scenariosApi: { list: vi.fn(), create: vi.fn(), addBranch: vi.fn(), remove: vi.fn(), status: vi.fn(), watchStream: vi.fn() },
}));

const MOCK_TREE: ScenarioTreeRecord = {
  id: "tree-1", root_plan_id: "plan-a", name: "SPX 5980 Breakdown -> 5950 Bounce",
  underlying_conid: 416904, underlying_symbol: "SPX",
  created_at: "2026-12-07T15:00:00Z", updated_at: "2026-12-07T15:00:00Z",
  nodes: [
    { id: "n1", tree_id: "tree-1", parent_node_id: null, plan_id: "plan-a", label: "Breakdown Put (<5980)",
      branch_kind: "primary", trigger_price: "5980", trigger_condition: "below", status: "ready", created_at: "2026-12-07T15:00:00Z" },
    { id: "n2", tree_id: "tree-1", parent_node_id: "n1", plan_id: "plan-b", label: "Bounce Call at 5950",
      branch_kind: "on_target", trigger_price: "5950", trigger_condition: "at_level", status: "ready", created_at: "2026-12-07T15:00:00Z" },
  ],
};

const plans: Plan[] = ["plan-a", "plan-b", "plan-c", "other"].map((id, i) => ({
  id, revision: 1, created_at: MOCK_TREE.created_at,
  draft: { conid: i === 3 ? 123 : 416904, instrument: "stock", entry: String(98 + i), trigger: null, stop: "90",
    targets: ["110"], risk_budget: "150", horizon: "swing", entry_expires_at: null, playbook: null, watching: false },
}));

function renderPanel(items: ScenarioTreeRecord[], saved: Plan[] = plans) {
  vi.mocked(scenariosApi.list).mockResolvedValue({ items });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = (data: Plan[]) => <QueryClientProvider client={client}><ScenarioTreePanel plans={data} /></QueryClientProvider>;
  const { rerender } = render(view(saved));
  return (data: Plan[]) => rerender(view(data));
}

function liveStatus(): ScenarioTreeLiveStatus {
  return {
    tree_id: MOCK_TREE.id, name: MOCK_TREE.name, underlying_conid: 416904, underlying_symbol: "SPX",
    checked_at: new Date().toISOString(), valid_until: new Date(Date.now() + 5000).toISOString(),
    market_data_type: "delayed", underlying_price: 96, order_submission: false,
    nodes: MOCK_TREE.nodes.map(n => ({ ...n, node_id: n.id, plan_revision: 1, option_live: null,
      surface_reason: null, surface_state: n.id === "n2" ? "ready_for_confirmation" : "watching" })),
  };
}

const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe("ScenarioTreePanel", () => {
  it("suggests the sole compatible plan with its own trigger and editable names", async () => {
    vi.mocked(scenariosApi.create).mockResolvedValue(MOCK_TREE);
    const second = { ...plans[1], draft: { ...plans[1].draft, trigger: "98.45" } };
    renderPanel([], [plans[0], second, plans[3]]);
    click("New scenario");
    change("Primary plan", "plan-a");
    expect(await screen.findByLabelText("Alternative 1 plan")).toHaveValue("plan-b");
    expect(screen.getByLabelText("Price ($)")).toHaveValue("98.45");
    expect(screen.getByLabelText("Underlying price")).toHaveValue("above");
    expect(screen.getByLabelText("Alternative 1 label")).toHaveValue("Breakout");
    expect(scenariosApi.create).not.toHaveBeenCalled();
    change("Primary label", "Retest");
    click("Save scenario");
    await waitFor(() => expect(scenariosApi.create).toHaveBeenCalledWith(expect.objectContaining({
      name: "SPX · Retest", primary_label: "Retest",
    })));
  });

  it("shows one editable alternative at a time and retains manual edits between paths", async () => {
    renderPanel([]);
    click("New scenario");
    change("Primary plan", "plan-a");
    await screen.findByLabelText("Alternative 1 plan");
    change("Alternative 1 plan", "plan-b");
    change("Price ($)", "97.50");
    click("Add path");
    expect(screen.getByLabelText("Alternative 2 plan")).toHaveValue("plan-c");
    expect(screen.getAllByLabelText("Price ($)")).toHaveLength(1);
    change("Edit alternative", "0");
    expect(screen.getByLabelText("Price ($)")).toHaveValue("97.50");
    click("Remove alternative");
    expect(screen.getByLabelText("Alternative 1 plan")).toHaveValue("plan-c");
    expect(screen.queryByLabelText("Edit alternative")).toBeNull();
  });

  it("never fills an underlying condition with a spread premium", async () => {
    const spread: Plan = { ...plans[2], draft: { ...plans[2].draft, instrument: "option_spread", conid: 333,
      spread: { underlying_conid: 416904, underlying_symbol: "SPX", long_conid: 333, short_conid: 444,
        long_strike: "100", short_strike: "105", spread_type: "bull_call", right: "C", expiry: "20270115" } } };
    renderPanel([], [plans[0], spread]);
    click("New scenario");
    change("Primary plan", "plan-a");
    expect(await screen.findByLabelText("Price ($)")).toHaveValue("");
    expect(screen.getByText("Save scenario")).toBeDisabled();
  });

  it("matches option and spread alternatives by underlying and ignores unanchored contracts", () => {
    const anchor = { underlying_conid: 416904, underlying_symbol: "SPX", direction: "up" as const,
      trigger_price: "102", target_price: "107", stop_price: "95", trigger_condition: "above" as const };
    const call: Plan = { ...plans[1], draft: { ...plans[1].draft, instrument: "option", conid: 222, option_anchor: anchor } };
    const spread: Plan = { ...plans[2], draft: { ...plans[2].draft, instrument: "option_spread", conid: 333,
      spread: { underlying_conid: 416904, underlying_symbol: "SPX", long_conid: 333, short_conid: 444,
        long_strike: "100", short_strike: "105", spread_type: "bull_call", right: "C", expiry: "20270115" } } };
    const draft = { ...initialScenario(), name: "Two alternatives", primaryLabel: "Primary", primaryPlanId: plans[0].id,
      alternatives: [call, spread].map(p => ({ label: p.id, planId: p.id, condition: "above" as const, price: "102" })) };
    const result = buildScenario(draft, [plans[0], call, spread], "SPX");
    expect(result.branches.map(b => b.plan_id)).toEqual(["plan-b", "plan-c"]);
    const missing = { ...call, draft: { ...call.draft, option_anchor: null } };
    expect(() => buildScenario(draft, [plans[0], missing, spread], "SPX")).toThrow(/same underlying/);
  });

  it("creates the first tree, filters alternatives and preserves inputs on failure", async () => {
    vi.spyOn(plansApi, "size").mockResolvedValue({ symbol: "SPX" } as Awaited<ReturnType<typeof plansApi.size>>);
    const submit = vi.spyOn(plansApi, "submit");
    vi.mocked(scenariosApi.create).mockRejectedValueOnce(new Error("Could not save")).mockResolvedValue(MOCK_TREE);
    renderPanel([]);
    click("New scenario");
    change("Scenario name", "Two paths");
    change("Primary plan", "plan-a");
    const options = Array.from((await screen.findByLabelText("Alternative 1 plan") as HTMLSelectElement).options);
    expect(options.map(o => o.value)).toEqual(["", "plan-b", "plan-c"]);
    change("Alternative 1 plan", "plan-b");
    change("Alternative 1 label", "Retest");
    change("Underlying price", "below");
    change("Price ($)", "96");
    await waitFor(() => expect(screen.getByText("Save scenario")).toBeEnabled());
    click("Save scenario");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not save");
    expect(screen.getByLabelText("Price ($)")).toHaveValue("96");
    click("Save scenario");
    await waitFor(() => expect(screen.queryByRole("form")).toBeNull());
    expect(scenariosApi.create).toHaveBeenCalledWith({
      name: "Two paths", primary_plan_id: "plan-a", primary_label: "Buy limit", underlying_conid: 416904,
      underlying_symbol: "SPX", branches: [{ plan_id: "plan-b", label: "Retest", branch_kind: "conditional",
        trigger_price: "96", trigger_condition: "below" }],
    });
    expect(submit).not.toHaveBeenCalled();
  });

  it("appends only an unused plan and rejects nonpositive prices", async () => {
    vi.mocked(scenariosApi.addBranch).mockResolvedValue(MOCK_TREE);
    renderPanel([MOCK_TREE]);
    fireEvent.click(await screen.findByLabelText("Scenario actions"));
    fireEvent.click(await screen.findByText("Add alternative"));
    change("Alternative 1 plan", "plan-c");
    expect(screen.getByLabelText("Price ($)")).toHaveValue("100");
    expect(screen.getByLabelText("Underlying price")).toHaveValue("below");
    change("Underlying price", "above");
    change("Alternative 1 label", "Continuation");
    change("Price ($)", "0");
    click("Save alternative");
    expect(await screen.findByRole("alert")).toHaveTextContent("positive");
    expect(scenariosApi.addBranch).not.toHaveBeenCalled();
    change("Price ($)", "105");
    click("Save alternative");
    await waitFor(() => expect(scenariosApi.addBranch).toHaveBeenCalledWith("tree-1", {
      plan_id: "plan-c", label: "Continuation", trigger_price: "105", trigger_condition: "above", branch_kind: "conditional",
    }));
  });

  it("requires preflight on a fresh revision and clears it when the plan changes", async () => {
    const submit = vi.spyOn(plansApi, "submit");
    vi.spyOn(plansApi, "preview").mockResolvedValue({ plan: plans[1], eligible: true, checked_at: new Date().toISOString(),
      sizing: { quantity: 1, planned_risk: "45" } } as Preview);
    vi.mocked(scenariosApi.status).mockResolvedValue(liveStatus());
    const update = renderPanel([MOCK_TREE]);
    fireEvent.click(await screen.findByLabelText("Scenario actions"));
    fireEvent.click(await screen.findByText("Refresh"));
    expect(await screen.findByText(/Delayed SPX/)).toBeVisible();
    expect(screen.getByText("Check preflight to arm")).toBeVisible();
    expect(screen.queryByText(/Hold 0.4s/)).toBeNull();
    click("Check preflight to arm");
    expect(await screen.findByText("Hold 0.4s to submit branch")).toBeVisible();
    update(plans.map(p => ({ ...p, revision: 2 })));
    expect(screen.queryByText("Check preflight to arm")).toBeNull();
    expect(screen.queryByText("Hold 0.4s to submit branch")).toBeNull();
    expect(submit).not.toHaveBeenCalled();
  });

  it("expires a snapshot and ignores the older of two overlapping requests", async () => {
    renderPanel([MOCK_TREE]);
    await screen.findByText("Refresh");
    vi.useFakeTimers();
    let finish!: (result: ScenarioTreeLiveStatus) => void;
    vi.mocked(scenariosApi.status).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }))
      .mockResolvedValueOnce(liveStatus());
    fireEvent.click(screen.getByLabelText("Scenario actions"));
    click("Refresh");
    fireEvent.click(screen.getByLabelText("Scenario actions"));
    await act(async () => { click("Refresh"); });
    expect(screen.getByText("Check preflight to arm")).toBeVisible();
    await act(async () => { await vi.advanceTimersByTimeAsync(5001); });
    await act(async () => finish(liveStatus()));
    expect(screen.queryByText("Check preflight to arm")).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("expired");
  });

  it("renders primary and conditional sub-plans with data-agent-hidden guard", async () => {
    vi.mocked(scenariosApi.list).mockResolvedValue({ items: [MOCK_TREE] });
    const { container } = render(<QueryClientProvider client={new QueryClient()}><ScenarioTreePanel plans={[]} /></QueryClientProvider>);
    await waitFor(() => expect(screen.getByText(/SPX 5980 Breakdown -> 5950 Bounce/i)).toBeInTheDocument());
    expect(screen.getByText(/Breakdown Put \(<5980\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Bounce Call at 5950/i)).toBeInTheDocument();
    expect(container.querySelector("[data-agent-hidden]")).not.toBeNull();
  });
});

it("focuses a unique trigger and removes the action when a linked plan disappears", async () => {
  const nodes = MOCK_TREE.nodes.map((node, index) => index ? node : { ...node, trigger_condition: null, trigger_price: null });
  vi.mocked(scenariosApi.list).mockResolvedValue({ items: [{ ...MOCK_TREE, nodes }] });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  let review: RegisteredReview | null = null;
  const registerReview = (_id: string, target: RegisteredReview | null) => { review = target; };
  const commands = () => review?.commands;
  const view = (saved: Plan[]) => <MemoryRouter><QueryClientProvider client={client}>
    <Routes><Route element={<Outlet context={{ registerReview }} />}>
      <Route index element={<ScenarioTreePanel plans={saved} />} />
    </Route></Routes>
  </QueryClientProvider></MemoryRouter>;
  const { rerender } = render(view(plans));
  const trigger = await screen.findByText("near $5950");
  const before = commands();
  expect(before?.run("focusTrigger")).toBe(true);
  expect(trigger).toHaveFocus();
  expect(scenariosApi.watchStream).not.toHaveBeenCalled();
  rerender(view(plans.slice(0, 1)));
  expect(before?.run("focusTrigger")).toBe(false);
  expect(commands()).toBeUndefined();
});
