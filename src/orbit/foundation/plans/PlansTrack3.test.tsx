import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useFoundationPreferences } from "../preferences";
import { ExecutionStylePicker } from "./ExecutionStylePicker";
import { PyramidAddControl } from "./PyramidAddControl";
import type { LiveOrbitTrade } from "../live/api";

function wrap(ui: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

afterEach(() => {
  useFoundationPreferences.getState().set({
    showExecutionStyle: false,
    enablePyramidAdds: false,
  });
});

describe("Track 3 Plans opt-in Pro controls", () => {
  it("hides ExecutionStylePicker by default and renders when opted-in", () => {
    const { rerender } = render(<ExecutionStylePicker value="standard" onChange={vi.fn()} />);
    expect(screen.queryByText(/Execution style/i)).toBeNull();

    useFoundationPreferences.getState().set({ showExecutionStyle: true });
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
