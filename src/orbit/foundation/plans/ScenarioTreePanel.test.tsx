import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ScenarioTreePanel } from "./ScenarioTreePanel";
import { scenariosApi } from "@/services/scenariosApi";
import type { ScenarioTreeRecord } from "@/types/scenarios";

vi.mock("@/services/scenariosApi", () => ({
  scenariosApi: { list: vi.fn(), remove: vi.fn(), status: vi.fn(), watchStream: vi.fn() },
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

describe("ScenarioTreePanel", () => {
  it("renders primary and conditional sub-plans with data-agent-hidden guard", async () => {
    vi.mocked(scenariosApi.list).mockResolvedValue({ items: [MOCK_TREE] });
    const { container } = render(<QueryClientProvider client={new QueryClient()}><ScenarioTreePanel plans={[]} /></QueryClientProvider>);
    await waitFor(() => expect(screen.getByText(/SPX 5980 Breakdown -> 5950 Bounce/i)).toBeInTheDocument());
    expect(screen.getByText(/Breakdown Put \(<5980\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Bounce Call at 5950/i)).toBeInTheDocument();
    expect(container.querySelector("[data-agent-hidden]")).not.toBeNull();
  });
});
