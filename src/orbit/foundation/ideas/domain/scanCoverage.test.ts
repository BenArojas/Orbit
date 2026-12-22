import { describe, expect, it } from "vitest";
import type { DiscoveryRow, DiscoveryState } from "@/types/ideasDiscovery";
import type { Evidence } from "@/types/marketScanner";
import { missingEvidenceMessage, scanCoverageMessage, scannerFilterLabel } from "./scanCoverage";

function makeRow(conid: number, overrides: Partial<Evidence> = {}): DiscoveryRow {
  return {
    candidate: {
      conid, symbol: `S${conid}`, name: null, fromBroker: true, fromLeaders: false,
      fromWatchlists: false, lists: [], providerRank: conid, scanValue: null, rsPercentile: null,
    },
    evidence: {
      conid, symbol: `S${conid}`, sector_etf: null, sector_source: null, rs_percentile: null,
      analysis: { playbooks: [] }, daily_as_of: "2026-12-21", intraday_as_of: null,
      valid_until: "2026-12-22T15:01:00Z", avg_dollar_volume_20d: 1_000_000, range_pct: null,
      session_dollar_volume: null, filter_state: "missing", filter_reasons: ["missing_price"],
      chart: [], quality: "partial", missing: ["quote", "sector_mapping"],
      ...overrides,
    } as Evidence,
    price: null,
    status: "missing",
    primaryPlaybook: null,
    matchedPlaybooks: [],
    nearMiss: null,
    sectorEtf: null,
    sectorStrength5d: null,
    dayChangePct: null,
    errorCode: null,
    asCandidate: { conid, symbol: `S${conid}`, name: `S${conid}`, lists: [], leader: false },
  };
}

describe("scanCoverage", () => {
  it("maps scanner filter states and reasons to plain-English labels", () => {
    expect(scannerFilterLabel(null)).toBe("Checking filters");
    expect(scannerFilterLabel({ filter_state: "verified", filter_reasons: [] })).toBe("Passed filters");
    expect(scannerFilterLabel({ filter_state: "filtered", filter_reasons: ["adv_below_min"] }))
      .toBe("20-day dollar volume below minimum");
    expect(scannerFilterLabel({ filter_state: "missing", filter_reasons: ["missing_range_pct"] }))
      .toBe("Waiting for the daily range");
  });

  it("summarizes missing filter inputs without leaking raw internal reason codes", () => {
    const quoteRow = makeRow(1, { filter_reasons: ["missing_price", "missing_range_pct"] });
    const historyRow = makeRow(2, { missing: ["daily_history"], filter_reasons: ["missing_adv_20d"] });
    expect(missingEvidenceMessage(quoteRow)).toBe("Needs a quote to verify this setup.");
    expect(missingEvidenceMessage(historyRow)).toBe("Needs daily history to verify this setup.");

    const coverage: DiscoveryState["coverage"] = {
      discovered: 3, inScope: 3, checked: 2, matched: 0, near: 0, noMatch: 0,
      missing: 2, pending: 0, deferred: 1, ineligible: 0, filtered: 0, failed: 0,
      deduplicatedCount: 0, brokerCount: 3, leaderCount: 0, watchlistCount: 0,
    };
    const msg = scanCoverageMessage({
      coverage,
      allRows: [quoteRow, historyRow],
      sectorSummary: { ahead: 5, available: 10, total: 11, missingNames: ["Utilities"] },
    });
    expect(msg).toContain("1 waiting for broker request capacity");
    expect(msg).toContain("1 needs a quote");
    expect(msg).toContain("1 needs daily history");
    expect(msg).toContain("Utilities data incomplete");
    expect(msg).not.toContain("sector_mapping");
  });
});
