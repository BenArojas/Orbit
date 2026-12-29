import { useEffect, useState } from "react";
import type { ThemeThresholds } from "@/types/themes";

interface ThemeThresholdsPanelProps {
  thresholds: ThemeThresholds;
  saving: boolean;
  onSave: (next: ThemeThresholds) => void;
}

function ThresholdSlider({
  id,
  label,
  value,
  display,
  min,
  max,
  step,
  onChange,
}: {
  id: string;
  label: string;
  value: number;
  display: string;
  min: number;
  max: number;
  step: number;
  onChange: (value: number) => void;
}) {
  return (
    <div className="themes-slider-row">
      <div className="themes-slider-top">
        <label htmlFor={id}>{label}</label>
        <output htmlFor={id}>{display}</output>
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(event) => onChange(Number(event.target.value))}
      />
    </div>
  );
}

function ThresholdsFooter() {
  return (
    <div className="themes-thresholds-foot">
      <p>
        <strong>Entry Ready</strong> requires a Top-5 healthy theme, Stage 2 alignment, rising 50 SMA, and price within the entry ceiling.
      </p>
      <p>
        <strong>Trim Strength</strong> flags over-extended leaders so you can trim 25–35% into demand while keeping your core.
      </p>
      <p>
        <strong>Theme Exit</strong> triggers if a stock breaks its 50 SMA or the theme falls below the breadth floor.
      </p>
    </div>
  );
}

export function ThemeThresholdsPanel({
  thresholds,
  saving,
  onSave,
}: ThemeThresholdsPanelProps) {
  const [draft, setDraft] = useState<ThemeThresholds>(thresholds);
  useEffect(() => {
    setDraft(thresholds);
  }, [thresholds]);

  const dirty =
    draft.entry_max_atr !== thresholds.entry_max_atr ||
    draft.trim_min_atr !== thresholds.trim_min_atr ||
    draft.breadth_floor_pct !== thresholds.breadth_floor_pct ||
    draft.min_price_usd !== thresholds.min_price_usd ||
    draft.min_avg_dollar_vol !== thresholds.min_avg_dollar_vol;

  return (
    <section className="themes-panel themes-thresholds-card" aria-label="Theme thresholds">
      <div className="themes-thresholds-head">
        <h2>Extension &amp; Theme Thresholds</h2>
        <p>
          Adjusting these updates which stocks earn an <strong>Entry Ready</strong>, <strong>Trim Strength</strong>, or <strong>Theme Exit</strong> badge.
        </p>
      </div>
      <div className="themes-slider-list">
        <ThresholdSlider
          id="theme-entry-max-atr"
          label="Entry Ready ceiling (above rising 50 SMA)"
          value={draft.entry_max_atr}
          display={`+${draft.entry_max_atr.toFixed(1)} ATR`}
          min={1.0}
          max={3.0}
          step={0.2}
          onChange={(entry_max_atr) => setDraft({ ...draft, entry_max_atr })}
        />
        <ThresholdSlider
          id="theme-trim-min-atr"
          label="Sell-into-Strength partial trim trigger"
          value={draft.trim_min_atr}
          display={`+${draft.trim_min_atr.toFixed(1)} ATR`}
          min={3.5}
          max={7.5}
          step={0.5}
          onChange={(trim_min_atr) => setDraft({ ...draft, trim_min_atr })}
        />
        <ThresholdSlider
          id="theme-breadth-floor"
          label="Theme exit breadth floor (% leaders > 50 SMA)"
          value={draft.breadth_floor_pct}
          display={`${Math.round(draft.breadth_floor_pct)}%`}
          min={30}
          max={65}
          step={5}
          onChange={(breadth_floor_pct) => setDraft({ ...draft, breadth_floor_pct })}
        />
      </div>
      <div className="themes-detail-actions">
        <button
          type="button"
          className="themes-primary-btn"
          disabled={!dirty || saving}
          onClick={() => onSave(draft)}
        >
          {saving ? "Saving…" : "Save thresholds"}
        </button>
        {dirty && (
          <button
            type="button"
            className="themes-quiet-btn"
            disabled={saving}
            onClick={() => setDraft(thresholds)}
          >
            Reset
          </button>
        )}
      </div>
      <ThresholdsFooter />
    </section>
  );
}
