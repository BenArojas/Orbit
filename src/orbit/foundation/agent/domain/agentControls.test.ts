import { expect, it } from "vitest";
import type { RegisteredReview, ReviewSnapshot } from "@/types/agentReview";
import { agentControls } from "./agentControls";

const target: RegisteredReview = {
  id: "hidden-id", identity: "hidden-identity", label: "Private",
  selection: { kind: "chart", conid: 314 },
  commands: { available: ["prepareAlert"], run: () => { throw new Error("No actions during preview"); } },
};

const ready: ReviewSnapshot = {
  status: "ready", label: "Private", review_id: "hidden-token", observed_at: null,
  valid_until: "2099-01-01T00:00:00Z",
  findings: [{ code: "setup_price_distance", title: "Private", severity: "info", evidence: [], detail: "Private",
    field: null, node_id: null, recheck: "" }],
  alert_proposal: { price: 98.25, direction: "crosses_above", conid: 314 },
};

it("exports control names for the displayed review without values or actions from other views", () => {
  expect(agentControls(["priceAlert", "riskBudget"], target, ready)).toEqual(["prepareAlert", "priceAlert"]);
  expect(agentControls(["priceAlert", "alertPrice", "alertDirection", "createAlert"], target, ready))
    .toEqual(["priceAlert", "alertDirection", "alertPrice", "createAlert"]);
  expect(agentControls(["priceAlert"], target, { ...ready, valid_until: "2000-01-01T00:00:00Z" })).toEqual([]);
  expect(agentControls(["riskBudget"], { id: "draft", identity: "draft", label: "Draft", findings: [] }, ready)).toEqual([]);
});

it("shares ordinary form labels only for the active form, preferring an open alert", () => {
  expect(agentControls(["priceAlert", "compareButton", "whySetup"])).toEqual([]);
  expect(agentControls(["optionPremium", "riskBudget"])).toEqual(["optionPremium", "riskBudget"]);
  expect(agentControls(["entryLimit", "riskBudget", "estimatedSize", "alertPrice", "alertDirection"]))
    .toEqual(["alertDirection", "alertPrice"]);
});
