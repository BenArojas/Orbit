import { describe, expect, it } from "vitest";
import type { ThemeThresholds } from "@/types/themes";
import {
  actionPresentation,
  atrScalePercent,
  dotToneForAtr,
  formatSignedAtr,
  formatSignedPct,
  formatWeeksLeading,
  formatWeeksLeadingLong,
  previewStockSignal,
  themeAlertPresentation,
} from "./themeFormatters";

const thresholds: ThemeThresholds = {
  entry_max_atr: 2.0,
  trim_min_atr: 5.0,
  breadth_floor_pct: 45,
  min_price_usd: 15,
  min_avg_dollar_vol: 25_000_000,
};

describe("themeFormatters", () => {
  it("clamps atrScalePercent between -2 and +8 ATR", () => {
    expect(atrScalePercent(-5)).toBe(0);
    expect(atrScalePercent(-2)).toBe(0);
    expect(atrScalePercent(0)).toBe(20);
    expect(atrScalePercent(5)).toBe(70);
    expect(atrScalePercent(12)).toBe(100);
  });

  it("formats signed ATR and percentage values cleanly", () => {
    expect(formatSignedAtr(1.44)).toBe("+1.4 ATR");
    expect(formatSignedAtr(-0.8)).toBe("-0.8 ATR");
    expect(formatSignedAtr(null)).toBe("—");
    expect(formatSignedPct(12.34)).toBe("+12.3%");
    expect(formatSignedPct(-4.56, 1)).toBe("-4.6%");
    expect(formatSignedPct(null)).toBe("—");
  });

  it("formats weeks leading short and long labels", () => {
    expect(formatWeeksLeading(0)).toBe("—");
    expect(formatWeeksLeading(14)).toBe("14w");
    expect(formatWeeksLeadingLong(0)).toBe("Not in Top 5");
    expect(formatWeeksLeadingLong(9)).toBe("9w in Top 5");
  });

  it("renders badges only for actionable states", () => {
    expect(actionPresentation("entry_ready")).toEqual({ isBadge: true, tone: "up", label: "Entry Ready" });
    expect(actionPresentation("trim_strength")).toEqual({ isBadge: true, tone: "warn", label: "Trim Strength" });
    expect(actionPresentation("theme_exit")).toEqual({ isBadge: true, tone: "down", label: "Theme Exit" });
    expect(actionPresentation("hold")).toEqual({ isBadge: false, tone: "neutral", label: "Hold core" });
    expect(actionPresentation("wait")).toEqual({ isBadge: false, tone: "neutral", label: "Wait" });
  });

  it("returns rail/header alert badges only for extended or exit", () => {
    expect(themeAlertPresentation("normal")).toBeNull();
    expect(themeAlertPresentation("extended")).toEqual({ isBadge: true, tone: "warn", label: "Extended" });
    expect(themeAlertPresentation("exit")).toEqual({ isBadge: true, tone: "down", label: "Exit" });
  });

  it("maps dot tones and previews stock signals against thresholds", () => {
    expect(dotToneForAtr(-0.8, thresholds)).toBe("down");
    expect(dotToneForAtr(5.2, thresholds)).toBe("warn");
    expect(dotToneForAtr(1.4, thresholds)).toBe("up");
    expect(dotToneForAtr(3.1, thresholds)).toBe("neutral");

    expect(
      previewStockSignal(
        { themeAlert: "normal", themeRank: 1, atrFromSma50: 1.4, sma50Rising: true, stage2Pass: true, isHeld: false },
        thresholds,
      ),
    ).toBe("entry_ready");
    expect(
      previewStockSignal(
        { themeAlert: "normal", themeRank: 1, atrFromSma50: 5.5, sma50Rising: true, stage2Pass: true, isHeld: true },
        thresholds,
      ),
    ).toBe("trim_strength");
    expect(
      previewStockSignal(
        { themeAlert: "exit", themeRank: 18, atrFromSma50: 1.0, sma50Rising: true, stage2Pass: true, isHeld: false },
        thresholds,
      ),
    ).toBe("theme_exit");
  });
});
