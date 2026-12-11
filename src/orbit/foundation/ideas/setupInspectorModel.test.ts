import { describe, expect, it } from "vitest";
import type { Analysis, Candidate } from "./api";
import {
  athCoverageSummary,
  buildSetupScanRows,
  defaultSetupPlaybook,
  filterSetupRows,
  formatSetupRule,
  setupAgentEvidence,
  setupOutcomeLabel,
  setupPlaybookOutcome,
  setupRowOutcome,
} from "./setupInspectorModel";

const nvda: Candidate = { conid: 1, symbol: "NVDA", name: "NVIDIA", lists: [], leader: true };
const kod: Candidate = { conid: 2, symbol: "KOD", name: "Kodiak", lists: [], leader: false };
const cdna: Candidate = { conid: 3, symbol: "CDNA", name: "CareDx", lists: [], leader: false };

const nvdaAnalysis: Analysis = {
  conid: 1,
  source: "tws",
  coverage: { daily: 753, weekly: 156, rs: "available", ath: "complete" },
  indicators: {},
  playbooks: [
    {
      id: "lpb",
      match: true,
      rules: [
        { rule: "above_sma_50", pass: true, value: 182, required: 175, coverage: "available" },
        { rule: "published_rs", pass: true, value: 96, required: 90, coverage: "available" },
      ],
    },
    { id: "bo", match: false, rules: [] },
  ],
};

const kodAnalysis: Analysis = {
  conid: 2,
  source: "tws",
  coverage: { daily: 753, weekly: 156, rs: "available", ath: "partial" },
  indicators: {},
  playbooks: [{ id: "lpb", match: false, rules: [{ rule: "published_rs", pass: false, value: 88, required: 90, coverage: "available" }] }],
};

describe("setupInspectorModel", () => {
  it("builds scan rows, classifies outcomes, and filters by matches / near / scanned", () => {
    const rows = buildSetupScanRows(
      [
        { candidate: nvda, query: { data: nvdaAnalysis, isError: false, error: null }, coverage: "evaluated" },
        { candidate: kod, query: { data: kodAnalysis, isError: false, error: null }, coverage: "evaluated" },
        { candidate: cdna, query: { data: undefined, isError: true, error: new Error("Missing bars") }, coverage: "unavailable" },
      ],
      [{ candidate: nvda, matches: [nvdaAnalysis.playbooks[0]] }],
      [{ candidate: kod, evaluation: kodAnalysis.playbooks[0], proximityPct: 2.2, missingSummary: "1 rule away" }],
      ["lpb"],
    );

    expect(rows.map(setupRowOutcome)).toEqual(["matched", "near", "needs-data"]);
    expect(filterSetupRows(rows, "matches").map((r) => r.candidate.symbol)).toEqual(["NVDA"]);
    expect(filterSetupRows(rows, "near").map((r) => r.candidate.symbol)).toEqual(["KOD"]);
    expect(filterSetupRows(rows, "scanned").map((r) => r.candidate.symbol)).toEqual(["NVDA", "KOD", "CDNA"]);
    expect(defaultSetupPlaybook(rows[0], ["lpb"])).toBe("lpb");
    expect(rows[2].issue).toBe("Missing bars");
  });

  it("formats rule labels, observed/required values, playbook outcomes, ATH coverage, and agent evidence", () => {
    expect(formatSetupRule({ rule: "above_sma_50", pass: true, value: 182, required: 175, coverage: "available" })).toEqual({
      label: "Close",
      observed: "$182.00",
      required: "Above 50-day SMA $175.00",
      prose: false,
    });
    expect(formatSetupRule({ rule: "published_rs", pass: false, value: 88, required: 90, coverage: "available" })).toEqual({
      label: "Published RS",
      observed: "88",
      required: "At least 90",
      prose: false,
    });
    expect(formatSetupRule({
      rule: "news_or_earnings_gap",
      pass: true,
      value: "{A:800015:L:en}Stock Market Today: Nasdaq Reverses Higher",
      required: true,
      coverage: "available",
    })).toEqual({
      label: "Qualifying news or earnings gap",
      observed: "Stock Market Today: Nasdaq Reverses Higher",
      required: "Yes",
      prose: true,
    });
    expect(setupPlaybookOutcome(nvdaAnalysis.playbooks[1], false)).toBe("off");
    expect(setupOutcomeLabel("off")).toBe("Off in this market");
    expect(athCoverageSummary("partial")).toEqual({ label: "All-time-high history partial", warn: true });
    expect(athCoverageSummary("complete")).toEqual({ label: "All-time-high history complete", warn: false });

    const evidence = setupAgentEvidence(
      { candidate: nvda, analysis: nvdaAnalysis, match: nvdaAnalysis.playbooks[0], complete: true },
      "lpb",
      "matched",
      "selective",
    );
    expect(evidence).toContain("Leader pullback");
    expect(evidence).toContain("Market stance: Selective");
    expect(evidence).toContain("753 daily bars");
    expect(evidence).toContain("Published RS: observed 96, required At least 90, pass");
  });
});
