import { expect, it } from "vitest";
import { marketTimestamp } from "./marketTimestamp";

it("displays market observations in Eastern time across daylight saving changes", () => {
  expect(marketTimestamp(Date.parse("2026-12-21T18:53:00Z"))).toContain("1:53:00 PM ET");
  expect(marketTimestamp(Date.parse("2026-07-21T17:53:00Z"))).toContain("1:53:00 PM ET");
});

it("preserves calendar bars without shifting them to the previous evening", () => {
  const midnight = Date.parse("2026-12-18T00:00:00Z");
  expect(marketTimestamp(midnight, true)).toBe("2026-12-18");
  expect(marketTimestamp(midnight)).toContain("Dec 17");
});
