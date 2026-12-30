import type { EmergingCluster, ThemeSummary } from "@/types/themes";
import { formatWeeksLeading, themeAlertPresentation } from "./domain/themeFormatters";

interface ThemeRailProps {
  themes: ThemeSummary[];
  selectedThemeId: string | null;
  emergingClusters: EmergingCluster[];
  onSelect: (themeId: string) => void;
  onTrackCluster: (cluster: EmergingCluster) => void;
  onOpenCreate: () => void;
}

function ThemeRailRow({
  theme,
  selected,
  onSelect,
}: {
  theme: ThemeSummary;
  selected: boolean;
  onSelect: (themeId: string) => void;
}) {
  const alert = themeAlertPresentation(theme.alert_state);
  const symbolLabel = theme.source === "custom" ? "CUSTOM" : (theme.benchmark_symbol ?? "—");

  return (
    <button
      type="button"
      className="themes-rail-row"
      aria-current={selected ? "true" : undefined}
      onClick={() => onSelect(theme.id)}
    >
      <div className="themes-rail-row-left">
        <span className="themes-rail-rank">{theme.rank}</span>
        <div className="themes-rail-titles">
          <span className="themes-rail-name">{theme.name}</span>
          <span className="themes-rail-sub">{symbolLabel}</span>
        </div>
      </div>
      <div className="themes-rail-row-right">
        {alert && (
          <span className="theme-badge" data-tone={alert.tone}>
            {alert.label}
          </span>
        )}
        <div className="themes-rail-stats">
          <strong>{formatWeeksLeading(theme.weeks_leading)}</strong>
          <span>RS {Math.round(theme.rs_score)}</span>
        </div>
      </div>
    </button>
  );
}

function RailSection({
  title,
  meta,
  items,
  selectedThemeId,
  onSelect,
}: {
  title: string;
  meta: string;
  items: ThemeSummary[];
  selectedThemeId: string | null;
  onSelect: (themeId: string) => void;
}) {
  return (
    <>
      <div className="themes-rail-header">
        <span className="themes-rail-label">{title}</span>
        <span className="themes-rail-meta">{meta}</span>
      </div>
      <div className="themes-rail-list">
        {items.map((theme) => (
          <ThemeRailRow
            key={theme.id}
            theme={theme}
            selected={theme.id === selectedThemeId}
            onSelect={onSelect}
          />
        ))}
      </div>
    </>
  );
}

function EmergingClustersFooter({
  clusters,
  onTrackCluster,
  onOpenCreate,
}: {
  clusters: EmergingCluster[];
  onTrackCluster: (cluster: EmergingCluster) => void;
  onOpenCreate: () => void;
}) {
  return (
    <div className="themes-rail-footer">
      {clusters.map((cluster) => (
        <div key={cluster.id} className="themes-cluster-row">
          <div className="themes-cluster-info">
            <div className="themes-cluster-title">Emerging: {cluster.label}</div>
            <div className="themes-cluster-sub">
              {cluster.stock_count} RS {Math.round(cluster.avg_rs_percentile)}+ stocks · no ETF
            </div>
          </div>
          <button
            type="button"
            className="themes-quiet-btn"
            onClick={() => onTrackCluster(cluster)}
          >
            + Track
          </button>
        </div>
      ))}
      <div className="themes-rail-add">
        <span className="themes-rail-meta">Custom baskets</span>
        <button type="button" className="themes-quiet-btn" onClick={onOpenCreate}>
          + Custom
        </button>
      </div>
    </div>
  );
}

export function ThemeRail({
  themes,
  selectedThemeId,
  emergingClusters,
  onSelect,
  onTrackCluster,
  onOpenCreate,
}: ThemeRailProps) {
  const top3 = themes.filter((theme) => theme.rank <= 3);
  const rest = themes.filter((theme) => theme.rank > 3);

  return (
    <aside className="themes-panel themes-rail" aria-label="Tracked themes">
      <div className="themes-rail-scroll">
        {top3.length > 0 && (
          <RailSection
            title="Top 3 Leading"
            meta="Tenure · RS"
            items={top3}
            selectedThemeId={selectedThemeId}
            onSelect={onSelect}
          />
        )}
        <RailSection
          title="Rest of Market"
          meta={`${themes.length} tracked`}
          items={rest}
          selectedThemeId={selectedThemeId}
          onSelect={onSelect}
        />
      </div>
      <EmergingClustersFooter
        clusters={emergingClusters}
        onTrackCluster={onTrackCluster}
        onOpenCreate={onOpenCreate}
      />
    </aside>
  );
}
