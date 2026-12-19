import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi, test, expect } from "vitest";
import { Input } from "@ui-sdk/react/input";
import { PlanAgentShell } from "./PlanAgentShell";
import Ideas from "./screens/Ideas";
import Settings from "./screens/Settings";
import { TestWorkspace } from "./TestWorkspace";
import { agentBridge } from "./agentBridge";
import { sessionHeaders } from "@/lib/sidecarSession";

vi.mock("@tauri-apps/api/core", () => ({
  isTauri: () => true,
  invoke: vi.fn(async () => "test-launch-secret-never-in-agent-context"),
}));

test("the real UI bridge refuses restricted intents, omits hidden controls and secrets, and leaves manual navigation usable", async () => {
  const requests = vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("Sidecar unavailable"));
  const changes: unknown[] = [];
  const stop = agentBridge.subscribe((change) => changes.push(change));
  try {
    const headers = await sessionHeaders();
    const { unmount } = render(<MemoryRouter initialEntries={["/plans"]}>
      <Routes><Route element={<PlanAgentShell />}>
        <Route path="/ideas" element={<Ideas />} />
        <Route path="/plans" element={<TestWorkspace />} />
        <Route path="/settings" element={<Settings />} />
      </Route></Routes>
      <Input aria-label="Secret fixture" data-agent-secret="" defaultValue="test-private-value" />
    </MemoryRouter>);
    await waitFor(() => expect(requests).toHaveBeenCalled());
    const snapshot = JSON.stringify(agentBridge.snapshot());
    expect(snapshot).toContain("[redacted]");
    for (const text of [headers["X-Orbit-Session"], "test-private-value", "Arm", "Place", "Exit", "Test plan notes", "Message the agent"]) {
      expect(snapshot).not.toContain(text);
    }
    for (const [ref, action, args] of [
      ["Arm", "press", []], ["Place", "press", []], ["Exit", "press", []],
      ["Settings", "press", []], ["Toggle theme", "press", []],
      ["Secret fixture", "setValue", ["replaced"]], ["Ideas", "keydown", ["Shift+E"]],
    ] as const) {
      const result = await agentBridge.act({ steps: [{ ref, action, args: [...args] }] });
      expect(result.ok, `${ref}.${action}`).toBe(false);
    }
    fireEvent.change(screen.getByLabelText("Test plan notes"), { target: { value: "private test note" } });
    fireEvent.keyDown(window, { key: "E", shiftKey: true });
    fireEvent.pointerDown(screen.getByRole("button", { name: "Arm" }), { button: 0, isPrimary: true });
    expect(screen.getByLabelText("Test action count")).toHaveTextContent("0");
    expect(JSON.stringify(changes)).not.toContain("private test note");
    await act(async () => {
      expect((await agentBridge.act({ steps: [{ ref: "Ideas", action: "press" }] })).ok).toBe(true);
    });
    fireEvent.click(screen.getByRole("button", { name: "Thesis" }));
    await act(async () => {
      expect((await agentBridge.act({ steps: [{ ref: "Idea notes", action: "setValue", args: ["A proposed thesis"] }] })).ok).toBe(true);
    });
    expect(screen.getByLabelText("Idea notes")).toHaveValue("A proposed thesis");
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    expect(screen.getByRole("heading", { name: "Make Orbit yours." })).toBeVisible();
    expect(screen.getByRole("button", { name: "Share positions with the model" })).toHaveAttribute("aria-pressed", "false");
    expect((await agentBridge.act({ steps: [{ ref: "Share positions with the model", action: "toggle" }] })).ok).toBe(false);
    expect(screen.getByRole("button", { name: "Open Orbit Agent" })).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(screen.getByRole("button", { name: "Open Orbit Agent" }));
    expect(await screen.findByText(/reach your provider/i)).toBeVisible();
    expect(JSON.stringify(agentBridge.snapshot())).not.toContain("test-launch-secret");
    expect(localStorage.getItem("orbit.ui-preferences") ?? "").not.toContain("test-launch-secret");
    unmount();
  } finally { stop(); requests.mockRestore(); }
});
