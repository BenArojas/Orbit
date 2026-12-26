import { describe, expect, it } from "vitest";
import { formatPlainTerm } from "./plainEnglish";

describe("Track 3 progressive disclosure & plain-English layer", () => {
  it("translates jargon in simple mode and appends pro labels in pro mode", () => {
    expect(formatPlainTerm("atr", false)).toBe("Normal daily swing");
    expect(formatPlainTerm("atr", true)).toBe("Normal daily swing (ATR (14))");
    expect(formatPlainTerm("rvol", false)).toBe("Volume vs. normal");
    expect(formatPlainTerm("dte", false)).toBe("Days left");
    expect(formatPlainTerm("delta", false)).toBe("Move per $1");
  });
});
