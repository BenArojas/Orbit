import { cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { RegisteredReview, ReviewSnapshot } from "@/types/agentReview";
import { AgentNextAction } from "./components/AgentNextAction";
import { agentNextStep } from "./domain/agentNextStep";
import { useWorkspaceCommands } from "./useWorkspaceCommands";

const target: RegisteredReview = {
  id: "preview", identity: "one", label: "Setup", selection: { kind: "setup", conid: 10 },
  commands: { available: ["showRules", "openChart"], run: vi.fn(() => true) },
};

function snapshot(code: string): ReviewSnapshot {
  return {
    status: "ready", label: "Setup", review_id: "current", valid_until: null, observed_at: null,
    findings: [{ code, severity: "info", title: "Open the chart", detail: "editPlan", evidence: [],
      recheck: "", field: null, node_id: null }],
  };
}

afterEach(() => { cleanup(); vi.clearAllMocks(); vi.useRealTimers(); });

it("chooses a single step from verified codes, ignoring prose and unregistered actions", () => {
  const failed = snapshot("setup_rules_failed");
  failed.findings.unshift(...snapshot("setup_chart_observation").findings);
  expect(agentNextStep(target, failed)?.action).toBe("showRules");
  expect(agentNextStep(target, snapshot("setup_rules_passed"))?.action).toBe("openChart");
  expect(agentNextStep(target, snapshot("setup_rules_missing"))?.action).toBe("showRules");
  expect(agentNextStep(target, snapshot("editPlan"))).toBeUndefined();
  expect(agentNextStep({ ...target, commands: undefined }, failed)).toBeUndefined();
  expect(agentNextStep(target, { ...failed, status: "changed" })).toBeUndefined();
  expect(agentNextStep(target, { ...failed, review_id: null })).toBeUndefined();
  expect(agentNextStep(target, { ...failed, valid_until: "invalid" })).toBeUndefined();
});

it("requires an explicit click and rechecks the evidence deadline on acceptance", () => {
  vi.useFakeTimers();
  const review = { ...snapshot("setup_rules_passed"), valid_until: new Date(Date.now() + 100).toISOString() };
  const onOpen = vi.fn();
  render(<AgentNextAction target={target} snapshot={review} onOpen={onOpen} />);
  expect(target.commands?.run).not.toHaveBeenCalled();
  vi.advanceTimersByTime(100);
  fireEvent.click(screen.getByRole("button"));
  expect(target.commands?.run).not.toHaveBeenCalled();
  expect(onOpen).not.toHaveBeenCalled();
  expect(screen.getByRole("status").textContent).toMatch(/changed/);
});

it("uses the latest handler and rejects old bindings after a revision change, withdrawal or unmount", () => {
  const edit = vi.fn();
  const { result, rerender, unmount } = renderHook(({ revision, enabled, callback }: { revision: string; enabled: boolean; callback: () => void }) =>
    useWorkspaceCommands(revision, enabled ? { editPlan: callback } : undefined),
    { initialProps: { revision: "1", enabled: true, callback: vi.fn() } });
  const original = result.current!;
  rerender({ revision: "1", enabled: true, callback: edit });
  expect(original.run("openChart")).toBe(false);
  expect(original.run("editPlan")).toBe(true);
  rerender({ revision: "2", enabled: true, callback: edit });
  expect(original.run("editPlan")).toBe(false);
  const newer = result.current!;
  rerender({ revision: "2", enabled: false, callback: edit });
  expect(newer.run("editPlan")).toBe(false);
  rerender({ revision: "1", enabled: true, callback: edit });
  expect(original.run("editPlan")).toBe(false);
  const last = result.current!;
  unmount();
  expect(last.run("editPlan")).toBe(false);
  expect(edit).toHaveBeenCalledOnce();
});

it("offers only current alert proposals matching the selected chart and requires a click", () => {
  const proposal = { conid: 10, price: 110.25, direction: "crosses_above" as const };
  const prepareAlert = vi.fn(() => true);
  const { result } = renderHook(() => useWorkspaceCommands("chart:10", { prepareAlert }));
  const chart: RegisteredReview = { ...target, selection: { kind: "chart", conid: 10 }, commands: result.current };
  const review = { ...snapshot("setup_price_distance"), valid_until: new Date(Date.now() + 10000).toISOString(),
    alert_proposal: proposal };
  expect(agentNextStep(chart, { ...review, alert_proposal: { ...proposal, conid: 20 } })).toBeUndefined();
  expect(agentNextStep(chart, { ...review, valid_until: null })).toBeUndefined();
  expect(agentNextStep(chart, review, Date.now() + 20000)).toBeUndefined();
  render(<AgentNextAction target={chart} snapshot={review} onOpen={vi.fn()} />);
  expect(prepareAlert).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Prepare alert above $110.25" }));
  expect(prepareAlert).toHaveBeenCalledExactlyOnceWith(proposal);
});

it("prioritizes a relevant available workflow without taking an action", () => {
  const commands = { available: ["focusTrigger", "compareSetups", "openWatchlists"] as const, run: vi.fn() };
  const setup = { ...target, commands };
  expect(agentNextStep(setup, snapshot("setup_rules_passed"))?.action).toBe("compareSetups");
  expect(agentNextStep(setup, snapshot("setup_rules_missing"))?.action).toBe("openWatchlists");
  const scenario: RegisteredReview = { ...setup, selection: { kind: "scenario", scenario_tree_id: "tree",
    revisions: { first: 1 }, updated_at: "now" } };
  expect(agentNextStep(scenario, snapshot("scenario_branch"))?.action).toBe("focusTrigger");
  expect(commands.run).not.toHaveBeenCalled();
});

it("lets a current chart request override a failed rule without executing the default", () => {
  const commands = { available: ["showRules", "openChart"] as const, run: vi.fn(() => true) };
  const exchange = { id: "turn", question: "Open the chart", reply: {
    status: "answered" as const, content: "Inspect the candles.", action: "openChart" as const,
  } };
  const review = snapshot("setup_rules_failed");
  render(<AgentNextAction target={{ ...target, commands }} snapshot={review} exchange={exchange} onOpen={vi.fn()} />);
  expect(commands.run).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Open the chart" }));
  expect(commands.run).toHaveBeenCalledWith("openChart", undefined, undefined);
  expect(agentNextStep(target, review, Date.now(), null)).toBeUndefined();
  expect(agentNextStep(target, review, Date.now(), "editPlan")).toBeUndefined();
});

it("labels a local fallback and hides it for blocked requests", () => {
  const props = { target, snapshot: snapshot("setup_rules_failed"), onOpen: vi.fn() };
  const turn = { id: "turn", question: "Why?", reply: { status: "unavailable" as const, content: "Offline" } };
  const view = render(<AgentNextAction {...props} exchange={turn} />);
  expect(screen.getByText("From Orbit’s local review")).toBeTruthy();
  view.rerender(<AgentNextAction {...props} exchange={{ ...turn, reply: { status: "blocked", content: "Blocked" } }} />);
  expect(screen.queryByRole("button")).toBeNull();
});
