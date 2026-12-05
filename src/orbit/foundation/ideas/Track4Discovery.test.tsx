import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { nearMissResults } from "./setupResults";
import { CatalystBadge } from "../components/CatalystBadge";
import { DailyRoutineDrawer } from "../routine/DailyRoutineDrawer";
import { detectMarketPhase } from "../routine/routineModel";
import type { Analysis, Candidate } from "./api";

describe("Track 4 discovery, catalysts, and routine", () => {
  it("ranks near-miss setups (1 rule away) ascending by proximity", () => {
    const candidates: Candidate[] = [
      { conid: 1, symbol: "FAR", name: null, lists: [], leader: false },
      { conid: 2, symbol: "CLOSE", name: null, lists: [], leader: false },
    ];
    const analyses: Analysis[] = [
      {
        conid: 1, source: "tws", coverage: { daily: 100, weekly: 50, rs: "top_30_only", ath: "verified" },
        indicators: {},
        playbooks: [{
          id: "bo", match: false, near_miss: true, proximity_pct: 3.5, missing_summary: "3.5% away from close above base high.",
          rules: [{ rule: "close_above_base_high", value: 96.5, required: 100, pass: false, coverage: "known" }],
        }],
      },
      {
        conid: 2, source: "tws", coverage: { daily: 100, weekly: 50, rs: "top_30_only", ath: "verified" },
        indicators: {},
        playbooks: [{
          id: "bo", match: false, near_miss: true, proximity_pct: 0.4, missing_summary: "0.4% away from close above base high.",
          rules: [{ rule: "close_above_base_high", value: 99.6, required: 100, pass: false, coverage: "known" }],
        }],
      },
    ];
    const near = nearMissResults(candidates, analyses, ["bo"]);
    expect(near.map((n) => n.candidate.symbol)).toEqual(["CLOSE", "FAR"]);
    expect(near[0].proximityPct).toBe(0.4);
  });

  it("renders Earnings in X days badge from catalyst snapshot", () => {
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <CatalystBadge
          conid={265598}
          symbol="AAPL"
          snapshot={{
            conid: 265598,
            symbol: "AAPL",
            earnings_date: "2026-12-08",
            days_to_earnings: 3,
            earnings_status: "available",
            ex_dividend_date: null,
            days_to_dividend: null,
            dividend_status: "unavailable",
            recent_news_count_24h: 0,
            latest_headline: null,
            has_orb_catalyst: false,
            source: "ibkr_wsh",
            as_of: "2026-12-05T15:00:00Z",
            note: null,
          }}
        />
      </QueryClientProvider>,
    );
    expect(screen.getByText("Earnings in 3 days")).toBeTruthy();
  });

  it("renders DailyRoutineDrawer and detects ET market phases", () => {
    expect(detectMarketPhase(new Date("2026-12-05T13:00:00Z"))).toBe("pre_market"); // 8:00 AM ET
    expect(detectMarketPhase(new Date("2026-12-05T16:00:00Z"))).toBe("open");       // 11:00 AM ET
    expect(detectMarketPhase(new Date("2026-12-05T21:00:00Z"))).toBe("close");      // 4:00 PM ET

    render(
      <MemoryRouter>
        <DailyRoutineDrawer open={true} onClose={() => {}} />
      </MemoryRouter>,
    );
    expect(screen.getByText("Today's Routine")).toBeTruthy();
  });
});
