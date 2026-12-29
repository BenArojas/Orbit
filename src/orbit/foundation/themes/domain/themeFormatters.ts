import type { StockActionSignal, ThemeAlertState, ThemeThresholds } from "@/types/themes";

const SCALE_MIN_ATR = -2;
const SCALE_MAX_ATR = 8;

export interface ActionPresentation {
  isBadge: boolean;
  tone: "up" | "warn" | "down" | "neutral";
  label: string;
}

export function atrScalePercent(atr: number): number {
  const clamped = Math.max(SCALE_MIN_ATR, Math.min(SCALE_MAX_ATR, atr));
  return ((clamped - SCALE_MIN_ATR) / (SCALE_MAX_ATR - SCALE_MIN_ATR)) * 100;
}

export function formatSignedAtr(atr: number | null): string {
  if (atr === null || !Number.isFinite(atr)) return "—";
  const sign = atr >= 0 ? "+" : "";
  return `${sign}${atr.toFixed(1)} ATR`;
}

export function formatSignedPct(pct: number | null, digits = 1): string {
  if (pct === null || !Number.isFinite(pct)) return "—";
  const sign = pct >= 0 ? "+" : "";
  return `${sign}${pct.toFixed(digits)}%`;
}

export function formatWeeksLeading(weeks: number): string {
  if (weeks <= 0) return "—";
  return `${weeks}w`;
}

export function formatWeeksLeadingLong(weeks: number): string {
  if (weeks <= 0) return "Not in Top 5";
  return `${weeks}w in Top 5`;
}

export function actionPresentation(signal: StockActionSignal): ActionPresentation {
  switch (signal) {
    case "entry_ready":
      return { isBadge: true, tone: "up", label: "Entry Ready" };
    case "trim_strength":
      return { isBadge: true, tone: "warn", label: "Trim Strength" };
    case "theme_exit":
      return { isBadge: true, tone: "down", label: "Theme Exit" };
    case "hold":
      return { isBadge: false, tone: "neutral", label: "Hold core" };
    default:
      return { isBadge: false, tone: "neutral", label: "Wait" };
  }
}

export function themeAlertPresentation(alert: ThemeAlertState): ActionPresentation | null {
  if (alert === "extended") return { isBadge: true, tone: "warn", label: "Extended" };
  if (alert === "exit") return { isBadge: true, tone: "down", label: "Exit" };
  return null;
}

export function dotToneForAtr(atr: number, thresholds: ThemeThresholds): "up" | "warn" | "down" | "neutral" {
  if (atr < -0.5) return "down";
  if (atr >= thresholds.trim_min_atr) return "warn";
  if (atr <= thresholds.entry_max_atr) return "up";
  return "neutral";
}

export function previewStockSignal(
  params: {
    themeAlert: ThemeAlertState;
    themeRank: number | null;
    atrFromSma50: number;
    sma50Rising: boolean;
    stage2Pass: boolean;
    isHeld: boolean;
  },
  thresholds: ThemeThresholds,
): StockActionSignal {
  if (params.themeAlert === "exit" || params.atrFromSma50 < -0.5 || !params.stage2Pass) {
    return params.isHeld || params.themeAlert === "exit" ? "theme_exit" : "wait";
  }
  if (params.atrFromSma50 >= thresholds.trim_min_atr) return "trim_strength";
  if (
    params.themeRank !== null &&
    params.themeRank <= 5 &&
    params.sma50Rising &&
    params.atrFromSma50 >= -0.5 &&
    params.atrFromSma50 <= thresholds.entry_max_atr
  ) {
    return "entry_ready";
  }
  return params.isHeld ? "hold" : "wait";
}
