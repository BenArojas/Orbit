import type { ThemeThresholds } from "@/types/themes";
import {
  atrScalePercent,
  dotToneForAtr,
  formatSignedAtr,
  formatSignedPct,
} from "./domain/themeFormatters";

interface StockExtensionScaleProps {
  atrFromSma50: number;
  pctFromSma50: number;
  thresholds: ThemeThresholds;
}

export function StockExtensionScale({
  atrFromSma50,
  pctFromSma50,
  thresholds,
}: StockExtensionScaleProps) {
  const zeroPct = atrScalePercent(0);
  const trimPct = atrScalePercent(thresholds.trim_min_atr);
  const dotPct = atrScalePercent(atrFromSma50);
  const tone = dotToneForAtr(atrFromSma50, thresholds);
  const title = `Ticks mark 50 SMA (0) and Trim (+${thresholds.trim_min_atr.toFixed(1)} ATR)`;

  return (
    <div className="themes-scale">
      <div className="themes-scale-labels">
        <strong>{formatSignedAtr(atrFromSma50)}</strong>
        <span>{formatSignedPct(pctFromSma50)}</span>
      </div>
      <div className="themes-scale-track" title={title} aria-hidden="true">
        <span className="themes-scale-tick" style={{ left: `${zeroPct}%` }} />
        <span className="themes-scale-tick" style={{ left: `${trimPct}%` }} />
        <span
          className="themes-scale-dot"
          data-tone={tone}
          style={{ left: `${dotPct}%` }}
        />
      </div>
    </div>
  );
}
