import { TickMarkType, type UTCTimestamp } from "lightweight-charts";
import { expect, it } from "vitest";
import { chartTimeLabels } from "./chartTimeLabels";

it.each([["2026-12-21T18:38:00Z", "13:38"], ["2026-07-21T18:38:00Z", "14:38"]])(
  "aligns intraday ticks and the crosshair with Eastern time for %s", (iso, expected) => {
    const time = Date.parse(iso) / 1000 as UTCTimestamp;
    const { localization, timeScale } = chartTimeLabels(true);
    expect(timeScale.tickMarkFormatter(time, TickMarkType.Time)).toBe(expected);
    expect(localization.timeFormatter(time)).toContain(expected + " ET");
  },
);

it("preserves the session date for completed daily candles", () => {
  const time = Date.parse("2026-12-21T00:00:00Z") / 1000 as UTCTimestamp;
  const { localization, timeScale } = chartTimeLabels(false);
  expect(timeScale.tickMarkFormatter(time, TickMarkType.DayOfMonth)).toBeNull();
  expect(localization.timeFormatter(time)).toBe("2026-12-21");
});
