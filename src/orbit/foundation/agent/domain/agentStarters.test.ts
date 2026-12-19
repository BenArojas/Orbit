import { describe, expect, it } from "vitest";
import { agentStarters } from "./agentStarters";

describe("Agent starter questions", () => {
  it.each(["setup", "chart", "plan", "scenario"] as const)("uses the %s review without inserting private values", (kind) => {
    const { title, questions } = agentStarters("/ideas", "IREN", kind);
    expect(title).toContain("review");
    expect(new Set(questions).size).toBe(3);
    expect(questions.join(" ")).not.toMatch(/IREN|\$/);
  });

  it("selects the active workspace or stock without extra lookups", () => {
    expect(agentStarters("/ideas").questions[0]).toContain("setup");
    expect(agentStarters("/plans").questions[0]).toContain("position size");
    expect(agentStarters("/live").questions[0]).toContain("trade");
    expect(agentStarters("/review").questions[0]).toContain("losing trade");
    expect(agentStarters("/ideas", "IREN").title).toContain("IREN");
  });
});
