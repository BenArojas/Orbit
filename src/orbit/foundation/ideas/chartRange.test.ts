import { describe, expect, it } from "vitest";
import { chartLogicalRange, defaultChartRange, isSessionOverlayWindow, timeframeForChartRange } from "./chartRange";

const seconds = (timestamp: string) => Date.parse(timestamp) / 1000;
const candles = (...dates: string[]) => dates.map((date) => ({ time: seconds(date) }));

describe("Ideas chart view ranges", () => {
  it("starts on three calendar months of daily candles, anchored to the newest candle", () => {
    expect(defaultChartRange("1d")).toBe("3m");
    const daily = candles("2026-02-27", "2026-02-28", "2026-03-02", "2026-05-31");
    expect(chartLogicalRange("3m", "1d", daily)).toEqual({ from: .5, to: 6 });
    expect(chartLogicalRange("all", "1d", daily)).toBeNull();
    expect(timeframeForChartRange("all", "5min")).toBe("5min");
  });

  it("resets short presets to the latest Eastern trading sessions", () => {
    const intraday = candles("2026-11-27T17:59:00Z", "2026-11-30T14:30:00Z", "2026-11-30T15:00:00Z");
    expect(timeframeForChartRange("1d", "1d")).toBe("5min");
    expect(chartLogicalRange("1d", "5min", intraday)).toEqual({ from: .5, to: 5 });
  });

  it("hides prior-session levels on daily charts and on intraday charts zoomed out past a week", () => {
    expect(isSessionOverlayWindow("5min", 23_400)).toBe(true);
    expect(isSessionOverlayWindow("5min", 10 * 86_400)).toBe(false);
    expect(isSessionOverlayWindow("1d", 23_400)).toBe(false);
    expect(isSessionOverlayWindow("5min", null)).toBe(false);
  });
});
