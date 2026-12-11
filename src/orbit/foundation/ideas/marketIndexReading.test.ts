import { describe, expect, it } from "vitest";
import type { CandleData, MarketInstrumentEvidence } from "@/modules/parallax/api";
import { easternMarketDate, marketIndexReading } from "./marketIndexReading";

const evidence: MarketInstrumentEvidence = {
  symbol: "SPY", name: null, conid: 1, session_date: "2026-11-27", close: 100, previous_close: 99,
  ema21: null, sma50: null, ema21_distance_pct: null, sma50_distance_pct: null,
  sma200: null, trend: null, above_sma50: null, unavailable_reason: null,
};

function quote(at: string, close: number): CandleData {
  return { time: Date.parse(at) / 1000, open: close, low: close, high: close, close, volume: 1 };
}

describe("benchmark session readings", () => {
  it("uses the last completed exchange session for the current live bar", () => {
    const live = quote("2026-11-30T15:00:00Z", 103);
    expect(marketIndexReading(evidence, live, "2026-11-27", "updating", "2026-11-30")).toMatchObject({
      value: 103, source: "intraday", live: true, change: { amount: 3, percent: .03 },
    });
  });

  it("shows completed and same-session moves against their actual prior close", () => {
    const final = marketIndexReading(evidence, undefined, "2026-11-27", "closed", "2026-11-27");
    expect(final.change).toEqual({ amount: 1, percent: 1 / 99 });
    const live = quote("2026-11-27T15:00:00Z", 97);
    expect(marketIndexReading(evidence, live, "2026-11-27", "updating", "2026-11-27").change)
      .toEqual({ amount: -2, percent: -2 / 99 });
  });

  it("does not label an older bar current or compare against a missing expected close", () => {
    const latest = quote("2026-11-30T15:00:00Z", 103);
    expect(marketIndexReading(evidence, latest, "2026-11-27", "updating", "2026-12-01")).toMatchObject({
      live: false, change: null, session: "2026-11-30",
    });
    expect(marketIndexReading(evidence, latest, "2026-11-30", "updating", "2026-11-30").change).toBeNull();
    const older = quote("2026-11-25T15:00:00Z", 97);
    expect(marketIndexReading(evidence, older, "2026-11-27", "closed", "2026-11-27").value).toBe(100);
  });

  it("uses the Eastern trading date near midnight UTC", () => {
    expect(easternMarketDate(Date.parse("2026-12-01T00:30:00Z") / 1000)).toBe("2026-11-30");
  });

  it("holds prior close while regular-hours feed is connecting and surfaces extended quotes outside RTH", () => {
    const pending = marketIndexReading(evidence, undefined, "2026-11-27", "connecting", "2026-11-30", true);
    expect(pending).toMatchObject({ source: "pending", value: null, extended: null });

    const withExt: MarketInstrumentEvidence = {
      ...evidence,
      extended: { session: "after_hours", price: 101.25, timestamp: Date.parse("2026-11-27T22:15:00Z") / 1000, change: 1.25, change_percent: 0.0125 },
    };
    const closed = marketIndexReading(withExt, undefined, "2026-11-27", "closed", "2026-11-27", false);
    expect(closed.source).toBe("close");
    expect(closed.extended).toEqual(withExt.extended);
  });
});
