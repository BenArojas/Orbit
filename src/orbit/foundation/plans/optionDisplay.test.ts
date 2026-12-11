import { describe, expect, it } from "vitest";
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
    expect(copilotPrompt).toContain("Spot $7046.57");
    expect(copilotPrompt).toContain("IV 16.8%");
  });
});
