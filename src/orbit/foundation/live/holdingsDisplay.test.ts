import { describe, expect, it } from "vitest";
import type { LiveHolding } from "./api";
import { groupHoldingPnl, holdingSide, measureHoldingsExposure } from "./holdingsDisplay";

function holding(symbol: string, quantity: number, marketValue: string | null, today?: string, unrealized?: string): LiveHolding {
  return { symbol, quantity, market_value: marketValue, daily_pnl: today ?? null, unrealized_pnl: unrealized ?? null } as LiveHolding;
}

describe("non-Orbit holdings analytics", () => {
  it("uses absolute exposure for gross and includes shorts in numeric shares and net", () => {
    const exposure = measureHoldingsExposure([
      holding("GH", 4, "8756.46"), holding("AMZN", 1, "252.42"), holding("OPEN", 6, "20.32"),
      holding("NOW", -20, "-22837.53"), holding("NO-VALUE", -1, null), holding("INVALID", 1, "Infinity"),
    ]);
    expect(exposure.valuedCount).toBe(4);
    expect(exposure.gross).toBeCloseTo(31866.73, 2);
    expect(exposure.long).toBeCloseTo(9029.2, 2);
    expect(exposure.short).toBeCloseTo(22837.53, 2);
    expect(exposure.net).toBeCloseTo(-13808.33);
    expect(exposure.rows.map(({ holding }) => holding.symbol)).toEqual(["NOW", "GH", "AMZN", "OPEN", "NO-VALUE", "INVALID"]);
    expect((exposure.rows[0].grossShare! * 100).toFixed(1)).toBe("71.7");
    expect(exposure.rows[5].marketValue).toBeNull();
    expect(holdingSide(exposure.rows[0].holding.quantity)).toBe("short");
  });

  it("separates a measured zero from an unavailable gross market value", () => {
    const noData = measureHoldingsExposure([holding("A", 1, " "), holding("B", -2, null)]);
    expect(noData).toMatchObject({ gross: null, net: null, valuedCount: 0 });
    const zero = measureHoldingsExposure([holding("A", 1, "0.00")]);
    expect(zero).toMatchObject({ gross: 0, net: 0, valuedCount: 1 });
    expect(zero.rows[0].grossShare).toBeNull();
  });

  it("keeps every P&L driver and preserves broker signs for shorts across both periods", () => {
    const holdings = [
      holding("A", 2, null, "10", "-8"), holding("B", -2, null, "14", "-13"),
      holding("C", 2, null, "3", "5"), holding("D", -1, null, "2", "9"),
      holding("E", -5, null, "-4", "1"), holding("F", 1, null, "0", "0"), holding("G", 10, null, "NaN"),
    ];
    const today = groupHoldingPnl(holdings, "today");
    expect(today.gains.map(({ holding }) => holding.symbol)).toEqual(["B", "A", "C", "D"]);
    expect(today.losses[0].holding.symbol).toBe("E");
    expect(today.flat[0].holding.symbol).toBe("F");
    expect(today.unavailable[0].holding.symbol).toBe("G");
    expect(today.net).toBe(25);
    const unrealized = groupHoldingPnl(holdings, "unrealized");
    expect(unrealized.losses.map(({ holding }) => holding.symbol)).toEqual(["B", "A"]);
    expect(unrealized.gains.map(({ holding }) => holding.symbol)).toEqual(["D", "C", "E"]);
    expect(groupHoldingPnl([holdings[6]], "today").net).toBeNull();
  });
});
