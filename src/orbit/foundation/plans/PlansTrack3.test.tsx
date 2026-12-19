import { act, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useFoundationPreferences } from "../preferences";
import { ExecutionStylePicker } from "./ExecutionStylePicker";
import { PyramidAddControl } from "./PyramidAddControl";
import { WorkingDrafts } from "./WorkingDrafts";
import type { LiveOrbitTrade } from "../live/api";
import type { ChartPlanDraft } from "@/types/chartPlanDraft";

function wrap(ui: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

afterEach(() => {
  act(() => useFoundationPreferences.getState().set({ showExecutionStyle: false, enablePyramidAdds: false }));
});

describe("Track 3 Plans opt-in Pro controls", () => {
  it("hides ExecutionStylePicker by default and renders when opted-in", () => {
    const { rerender } = render(<ExecutionStylePicker value="standard" onChange={vi.fn()} />);
    expect(screen.queryByText(/Execution style/i)).toBeNull();

    act(() => useFoundationPreferences.getState().set({ showExecutionStyle: true }));
    rerender(<ExecutionStylePicker value="adaptive_normal" onChange={vi.fn()} />);
    expect(screen.getByText(/IBKR Adaptive \(Normal\)/i)).toBeTruthy();
  });

  it("gates PyramidAddControl behind opt-in and breakeven lock", () => {
    const lockedTrade = {
      plan_id: "p1",
      conid: 265598,
      symbol: "AAPL",
      instrument: "stock",
      horizon: "swing",
      can_pyramid_add: false,
      targets: [],
    } as unknown as LiveOrbitTrade;

    useFoundationPreferences.getState().set({ enablePyramidAdds: true });
    wrap(<PyramidAddControl trade={lockedTrade} />);
    const lockedBtn = screen.getByRole("button", { name: /Add Lot 2 \(locked until breakeven\)/i });
    expect((lockedBtn as HTMLButtonElement).disabled).toBe(true);
  });
});

const workingDraft: ChartPlanDraft = {
  id: "draft-track", revision: 1, reason: null,
  fields: { symbol: "NVDA", conid: 1, entry: "185", stop: "175", targets: ["195", "210"],
    riskBudget: "500", horizon: "swing", playbook: null, trigger: "", watching: false, entryExpiresAt: null },
};

describe("Working draft preview", () => {
  it("shows saved levels on the standalone track and moves them inline in the compact view", () => {
    const reopen = vi.fn();
    const { rerender } = render(<WorkingDrafts drafts={[workingDraft]} reopen={reopen} />);
    expect(screen.getByText("Saved price levels")).toBeVisible();
    expect(screen.getByText("Target 2")).toBeVisible();
    expect(screen.getByText("$210.00")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Reopen NVDA draft" }));
    expect(reopen).toHaveBeenCalledWith(workingDraft);
    rerender(<WorkingDrafts drafts={[workingDraft]} reopen={reopen} compact />);
    expect(screen.queryByText("Saved price levels")).toBeNull();
    expect(screen.getByText("$210.00")).toBeVisible();
  });

  it.each(["", "185", "1".repeat(400)])("falls back to saved numbers with an invalid or coincident stop %s", (stop) => {
    const draft = { ...workingDraft, fields: { ...workingDraft.fields, stop } };
    render(<WorkingDrafts drafts={[draft]} reopen={vi.fn()} />);
    expect(screen.queryByText("Saved price levels")).toBeNull();
    expect(screen.getByText("Protective stop")).toBeVisible();
    expect(screen.getByText("$210.00")).toBeVisible();
  });

  it("confirms and discards a saved working draft by ticker name and surfaces discard errors", async () => {
    const onDiscard = vi.fn().mockRejectedValueOnce(new Error("This draft changed.")).mockResolvedValueOnce(undefined);
    render(<WorkingDrafts drafts={[workingDraft]} reopen={vi.fn()} onDiscard={onDiscard} />);

    fireEvent.click(screen.getByRole("button", { name: "Discard NVDA draft" }));
    expect(screen.getByText(/Discard the saved NVDA working draft/)).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText(/Discard the saved NVDA working draft/)).toBeNull();
    expect(onDiscard).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Discard NVDA draft" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm discard NVDA" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This draft changed.");
    expect(onDiscard).toHaveBeenCalledWith(workingDraft);

    fireEvent.click(screen.getByRole("button", { name: "Confirm discard NVDA" }));
    expect(onDiscard).toHaveBeenCalledTimes(2);
  });
});
