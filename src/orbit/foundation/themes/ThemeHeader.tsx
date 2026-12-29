import type { ThemeSummary } from "@/types/themes";
import {
  formatSignedAtr,
  formatSignedPct,
  formatWeeksLeadingLong,
  themeAlertPresentation,
} from "./domain/themeFormatters";

interface ThemeHeaderProps {
  theme: ThemeSummary;
  refreshing: boolean;
  onRefreshTheme: (themeId: string) => void;
  onEditCustom?: (theme: ThemeSummary) => void;
  onDeleteCustom?: (theme: ThemeSummary) => void;
}

function ThemeHeaderActions({
  theme,
  refreshing,
  onRefreshTheme,
  onEditCustom,
  onDeleteCustom,
}: ThemeHeaderProps) {
  const showRefresh = theme.coverage !== "ready";
  return (
    <div className="themes-header-actions">
      {showRefresh && (
        <button
          type="button"
          className="themes-quiet-btn"
          disabled={refreshing}
          onClick={() => onRefreshTheme(theme.id)}
        >
          {refreshing ? "Refreshing…" : "Refresh theme"}
        </button>
      )}
      {theme.source === "custom" && onEditCustom && (
        <button type="button" className="themes-quiet-btn" onClick={() => onEditCustom(theme)}>
          Edit
        </button>
      )}
      {theme.source === "custom" && onDeleteCustom && (
        <button type="button" className="themes-danger-btn" onClick={() => onDeleteCustom(theme)}>
          Delete
        </button>
      )}
    </div>
  );
}

export function ThemeHeader(props: ThemeHeaderProps) {
  const { theme } = props;
  const alert = themeAlertPresentation(theme.alert_state);
  const symbolLabel = theme.source === "custom" ? "CUSTOM" : (theme.benchmark_symbol ?? "—");
  const breadthText = theme.breadth_pct === null ? "—" : `${Math.round(theme.breadth_pct)}%`;
  const rs3mText = formatSignedPct(theme.rs_3m_pct);
  const weeksText = formatWeeksLeadingLong(theme.weeks_leading);

  return (
    <section className="themes-panel themes-header-card" aria-label={`${theme.name} summary`}>
      <div className="themes-header-top">
        <div className="themes-header-title">
          <h1>{theme.name}</h1>
          <span className="themes-header-symbol">
            {symbolLabel} · #{theme.rank}
          </span>
          {alert && (
            <span className="theme-badge" data-tone={alert.tone}>
              {alert.label}
            </span>
          )}
        </div>
        <ThemeHeaderActions {...props} />
      </div>

      <div className="themes-header-stats">
        <span title="Consecutive weekly closes ranked inside the Top 5 themes">
          <strong>{weeksText}</strong>
        </span>
        <span>
          RS <strong>{Math.round(theme.rs_score)}</strong> ({rs3mText} vs SPY 3M)
        </span>
        <span>
          Breadth{" "}
          <strong data-tone={theme.alert_state === "exit" ? "down" : undefined}>
            {breadthText}
          </strong>{" "}
          &gt; 50 SMA
        </span>
        <span>
          Group <strong>{formatSignedAtr(theme.group_atr50)}</strong>
        </span>
      </div>

      <p className="themes-posture">{theme.posture_note}</p>
    </section>
  );
}
