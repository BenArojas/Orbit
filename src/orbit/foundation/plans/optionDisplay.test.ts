import { describe, expect, it } from "vitest";
import { nextSessionCloseInfo } from "./OptionEntryExpiry";
import {
  buildCopilotAgentPrompt,
  buildOptionAgentPrompt,
  formatOptionDate,
  formatStrategySummary,
  formatUsd,
  legFillPrice,
  optionMidPrice,
} from "./optionDisplay";

describe("optionDisplay helpers", () => {
  it("formats YYYYMMDD dates, strategy summaries, USD currency, and mid/fill prices", () => {
    expect(formatOptionDate("20270129")).toBe("2027-01-29");
    expect(formatStrategySummary("SPX 20261211 $7045/$7055 Bull Call Spread")).toBe("SPX 2026-12-11 $7045/$7055 Bull Call Spread");
    expect(formatUsd("2400.00")).toBe("$2,400.00");
    expect(optionMidPrice(2.15, 2.25)).toBe(2.2);
    expect(optionMidPrice(null, 2.25)).toBeNull();
    expect(legFillPrice({ conid: 1, right: "C", bid: 2.15, ask: 2.25, mid: 2.2, last: 2.2, spread: 0.1, spread_pct: 0.04, volume: 100, liquidity_status: "liquid", liquidity_warning: null, pro_details: { delta: 0.5, gamma: null, theta: null, vega: null, iv: 0.5, dte: 30 } })).toBe("2.20");
    expect(legFillPrice({ conid: 1, right: "C", bid: null, ask: null, mid: null, last: null, spread: null, spread_pct: null, volume: null, liquidity_status: "unavailable", liquidity_warning: null, pro_details: { delta: null, gamma: null, theta: null, vega: null, iv: null, dte: 30 } })).toBeNull();
  });

  it("builds rich Ask Agent prompts for both Option Planner and Options Copilot", () => {
    const optPrompt = buildOptionAgentPrompt(
      { conid: 9012, instrument: "option", entry: "2.20", trigger: null, stop: null, targets: [], risk_budget: "500", horizon: "swing", entry_expires_at: null, playbook: null, watching: false },
      { contractId: 9012, underlyingConid: 500, expiration: "20270129", strike: 12, right: "C", type: "call", symbol: "IREN", bid: 2.15, ask: 2.25, lastPrice: 2.2, volume: 400, delta: 0.54, bidSize: 10, askSize: 10, greeks: { delta: 0.54, gamma: 0.04, theta: -0.03, vega: 0.11, impliedVol: 0.62 }, greeks_status: "available", market_data_type: "live", freshness: "fresh" },
      { symbol: "IREN", expiry: "2027-01-29", strike: "12", right: "call", sizing: { quantity: 2, planned_risk: "440.00" } } as never,
    );
    expect(optPrompt).toContain("IREN: 2027-01-29 $12 call");
    expect(optPrompt).toContain("Bid $2.15 / Ask $2.25");
    expect(optPrompt).toContain("2 contract(s), planned risk $440.00");

    const copilotPrompt = buildCopilotAgentPrompt(
      { underlying_conid: 416904, underlying_symbol: "SPX", underlying_sec_type: "IND", spot_price: 7046.57, expiration: "20261211", dte: 1, chart_levels: {}, expected_move: 89.05, smaller_underlying_hint: null, choices: [] },
      {
        tier: "steady", label: "Steady (Debit Spread)", strategy_summary: "SPX 20261211 $7045/$7055 Bull Call Spread", instrument: "option_spread",
        risk_card: { headline: "Max you can lose: $420.", max_loss: "420", estimated_profit_at_target: "580.00", breakeven: "7049.20", contracts: 1, net_cost_per_contract: "420.00", liquidity_status: "liquid", liquidity_warning: null },
        pro_details: { delta: 0.24, gamma: 0.006, theta: -0.95, vega: 0.42, iv: 0.168, dte: 1 },
        suggested_draft: { conid: 9001, instrument: "option_spread", entry: "4.20", trigger: null, stop: null, targets: [], risk_budget: "500", horizon: "intraday", entry_expires_at: null, playbook: null, watching: true },
      },
    );
    expect(copilotPrompt).toContain("SPX 2026-12-11 $7045/$7055 Bull Call Spread");
    expect(copilotPrompt).toContain("Spot $7,046.57");
    expect(copilotPrompt).toContain("IV 16.8%");
  });
  it("handles manual conid mismatch, spread plans, and unquoted Copilot masking in Agent prompts", () => {
    const manualPrompt = buildOptionAgentPrompt(
      { conid: 777777, instrument: "option", entry: "3.00", trigger: null, stop: null, targets: [], risk_budget: "600", horizon: "swing", entry_expires_at: null, playbook: null, watching: false },
      { contractId: 9012, underlyingConid: 500, expiration: "20270129", strike: 12, right: "C", type: "call", symbol: "IREN", bid: 2.15, ask: 2.25, lastPrice: 2.2, volume: 400, delta: 0.54, bidSize: 10, askSize: 10, greeks: null, greeks_status: "unavailable", market_data_type: "live", freshness: "fresh" },
      undefined,
    );
    expect(manualPrompt).toContain("contract 777777");
    expect(manualPrompt).not.toContain("IREN");

    const spreadPrompt = buildOptionAgentPrompt(
      {
        conid: 9001, instrument: "option_spread", entry: "4.20", trigger: null, stop: null, targets: [], risk_budget: "500", horizon: "intraday", entry_expires_at: null, playbook: null, watching: true,
        spread: { spread_type: "bull_call", long_conid: 9001, short_conid: 9002, long_strike: "7045", short_strike: "7055", expiry: "20261211", right: "C", underlying_conid: 416904, underlying_symbol: "SPX" },
      },
      undefined,
      { symbol: "SPX", sizing: { quantity: 1, planned_risk: "420.00" } } as never,
    );
    expect(spreadPrompt).toContain("vertical debit spread plan for SPX");
    expect(spreadPrompt).toContain("$7045/$7055 Bull Call Spread");
    expect(spreadPrompt).toContain("Net debit limit: $4.20");

    const unquotedPrompt = buildCopilotAgentPrompt(
      { underlying_conid: 416904, underlying_symbol: "SPX", underlying_sec_type: "IND", spot_price: 7046.57, expiration: "20261211", dte: 0, chart_levels: {}, expected_move: 89.05, smaller_underlying_hint: null, choices: [] },
      {
        tier: "balanced", label: "Balanced (~0.50 Delta)", strategy_summary: "SPX 20261211 $7045 Call (single leg)", instrument: "option",
        risk_card: { headline: "Live bid/ask quote unavailable.", max_loss: "0", estimated_profit_at_target: "0.00", breakeven: "7045.05", contracts: 0, net_cost_per_contract: "0.00", liquidity_status: "unavailable", liquidity_warning: "Live bid/ask quote unavailable." },
        pro_details: { delta: null, gamma: null, theta: null, vega: null, iv: null, dte: 0 },
        suggested_draft: { conid: 9002, instrument: "option", entry: "0.05", trigger: null, stop: null, targets: [], risk_budget: "500", horizon: "intraday", entry_expires_at: null, playbook: null, watching: true },
      },
    );
    expect(unquotedPrompt).toContain("unavailable without live bid/ask quotes");
    expect(unquotedPrompt).not.toContain("7045.05");
  });

  it("rolls nextSessionCloseInfo forward after 4:00 PM ET and on weekends", () => {
    // Monday Nov 30, 2026 10:00 AM EST (15:00 UTC) -> same day 4:00 PM EST (21:00 UTC)
    expect(nextSessionCloseInfo(new Date("2026-11-30T15:00:00Z"))).toEqual({ iso: "2026-11-30T21:00:00Z", isToday: true });
    // Monday Nov 30, 2026 7:30 PM EST (Dec 1 00:30 UTC) -> Tuesday Dec 1 4:00 PM EST (21:00 UTC)
    expect(nextSessionCloseInfo(new Date("2026-12-01T00:30:00Z"))).toEqual({ iso: "2026-12-01T21:00:00Z", isToday: false });
    // Friday Dec 4, 2026 5:00 PM EST (22:00 UTC) -> Monday Dec 7 4:00 PM EST (21:00 UTC)
    expect(nextSessionCloseInfo(new Date("2026-12-04T22:00:00Z"))).toEqual({ iso: "2026-12-07T21:00:00Z", isToday: false });
    // Saturday Dec 5, 2026 12:00 PM EST (17:00 UTC) -> Monday Dec 7 4:00 PM EST (21:00 UTC)
    expect(nextSessionCloseInfo(new Date("2026-12-05T17:00:00Z"))).toEqual({ iso: "2026-12-07T21:00:00Z", isToday: false });
  });
});
