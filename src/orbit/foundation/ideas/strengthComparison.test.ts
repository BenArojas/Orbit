import { describe, expect, it } from "vitest";
import type { StrengthBar, StrengthWindow } from "@/types/strengthCompare";
import { compareStrength } from "./strengthComparison";

const OPEN = Date.parse("2026-12-23T14:30:00Z") / 1000;
const SESSION: StrengthWindow = { open: OPEN, close: OPEN + 390 * 60 };

function bar(time: number, open: number, close: number, complete = true): StrengthBar {
  return { time, open, high: Math.max(open, close), low: Math.min(open, close), close, volume: 100, complete };
}

describe("compareStrength", () => {
  it("anchors intraday readings to the session opening bar when both series have it", () => {
    const stock = [bar(OPEN, 100, 100), bar(OPEN + 60, 100, 103, false)];
    const spy = [bar(OPEN, 100, 100), bar(OPEN + 60, 100, 101, false)];
    const reading = compareStrength(stock, spy, SESSION);
    expect(reading).not.toBeNull();
    expect(reading!.anchoredAtOpen).toBe(true);
    expect(reading!.gap).toBeCloseTo(2.0, 6);
    expect(reading!.start).toBe(OPEN);
    expect(reading!.forming).toBe(true);
  });

  it("falls back to the first shared bar when a stock opens after 09:30 ET", () => {
    const firstTrade = OPEN + 6 * 60; // 09:36 ET
    const latest = OPEN + 116 * 60; // 11:26 ET
    const stock = [bar(firstTrade, 10, 10), bar(latest, 11.5, 11.888)];
    const spy = [bar(OPEN, 600, 600), bar(firstTrade, 600, 600), bar(latest, 600.5, 600.72)];
    const reading = compareStrength(stock, spy, SESSION);
    expect(reading).not.toBeNull();
    expect(reading!.anchoredAtOpen).toBe(false);
    expect(reading!.start).toBe(firstTrade);
    expect(reading!.asOf).toBe(latest);
    expect(reading!.stockChange).toBeCloseTo(18.88, 2);
    expect(reading!.benchmarkChange).toBeCloseTo(0.12, 2);
    expect(reading!.gap).toBeCloseTo(18.76, 2);
  });

  it("returns null when a late-opening stock only has one shared bar", () => {
    const firstTrade = OPEN + 6 * 60;
    const stock = [bar(firstTrade, 10, 10.5)];
    const spy = [bar(OPEN, 600, 600), bar(firstTrade, 600, 600.1)];
    expect(compareStrength(stock, spy, SESSION)).toBeNull();
  });

  it("computes non-intraday readings from two or more shared completed bars", () => {
    const d1 = Date.parse("2026-12-01T00:00:00Z") / 1000;
    const d2 = Date.parse("2026-12-02T00:00:00Z") / 1000;
    const reading = compareStrength([bar(d1, 50, 50), bar(d2, 51, 55)], [bar(d1, 500, 500), bar(d2, 501, 510)], null);
    expect(reading).not.toBeNull();
    expect(reading!.anchoredAtOpen).toBe(false);
    expect(reading!.gap).toBeCloseTo(8.0, 6);
  });
});
