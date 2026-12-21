import { expect, it } from "vitest";
import { requestedBudget } from "./requestedBudget";

it("copies a single explicit budget from the current request", () => {
  expect(requestedBudget("I want to change the risk budget to $35. Can you get it ready for me without saving?")).toBe("35");
  expect(requestedBudget("Set my risk budget to $35.75")).toBe("35.75");
});

it.each(["Don't set risk budget to 35", "Set risk budget to 5%", "Change risk budget to 0",
  "Raise risk budget by $5", "Set risk budget to $35 or $40", "If I set risk budget to $35 what happens?",
  "Move the stop to $35", "Set risk budget to $1,000", "Change risk budget to $50.123",
])("leaves the existing draft alone for %s", question => {
  expect(requestedBudget(question)).toBeUndefined();
});
