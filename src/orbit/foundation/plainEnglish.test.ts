import { describe, expect, it } from "vitest";
import { formatPlainTerm, PLAIN_TERMS } from "./plainEnglish";
import { useFoundationPreferences } from "./preferences";

describe("Track 3 progressive disclosure & plain-English layer", () => {
  it("keeps all Pro opt-in features OFF by default", () => {
    const state = useFoundationPreferences.getState();
    expect(state.proDetails).toBe(false);
    expect(state.showLevel2Card).toBe(false);
    expect(state.showExecutionStyle).toBe(false);
    expect(state.enableShortSelling).toBe(false);
    expect(state.enablePyramidAdds).toBe(false);
    expect(state.showRawGreeks).toBe(false);
    expect(state.showExtendedHours).toBe(false);
  });

  it("translates jargon in simple mode and appends pro labels in pro mode", () => {
    expect(formatPlainTerm("atr", false)).toBe("Normal daily swing");
    expect(formatPlainTerm("atr", true)).toBe("Normal daily swing (ATR (14))");
    expect(formatPlainTerm("rvol", false)).toBe("Volume vs. normal");
    expect(formatPlainTerm("dte", false)).toBe("Days left");
    expect(formatPlainTerm("delta", false)).toBe("Move per $1");
    expect(PLAIN_TERMS.beta.plain).toBe("Move per 1% market move");
  });
});
