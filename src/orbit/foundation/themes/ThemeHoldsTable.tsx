import type { ThemeHoldItem, ThemeThresholds } from "@/types/themes";
import { actionPresentation } from "./domain/themeFormatters";
import { StockExtensionScale } from "./StockExtensionScale";

interface ThemeHoldsTableProps {
  items: ThemeHoldItem[];
  thresholds: ThemeThresholds;
  loading: boolean;
  loggingSymbol: string | null;
  onTrim: (item: ThemeHoldItem) => void;
  onInspect: (item: ThemeHoldItem) => void;
}

function HoldRow({
  item,
  thresholds,
  busy,
  onTrim,
  onInspect,
}: {
  item: ThemeHoldItem;
  thresholds: ThemeThresholds;
  busy: boolean;
  onTrim: (item: ThemeHoldItem) => void;
  onInspect: (item: ThemeHoldItem) => void;
}) {
  const action = actionPresentation(item.action_signal);
  const rankLabel = item.theme_rank !== null ? `#${item.theme_rank}` : "—";
  const breadthLabel =
    item.theme_breadth_pct !== null ? `${Math.round(item.theme_breadth_pct)}% > 50 SMA` : "Breadth pending";
  const healthSub =
    item.theme_weeks_leading > 0
      ? `Holding ${item.theme_weeks_leading}w · ${breadthLabel}`
      : breadthLabel;

  return (
    <tr>
      <td>
        <div className="themes-stock-cell">
          <span className="themes-stock-symbol">{item.symbol}</span>
          <span className="themes-stock-sub">
            {item.shares} sh{item.trims_logged > 0 ? ` · ${item.trims_logged} trimmed` : ""}
          </span>
        </div>
      </td>
      <td>
        <div className="themes-stock-cell">
          <span className="themes-stock-sub">
            <strong>{item.theme_name}</strong> <span className="themes-mono">{rankLabel}</span>
          </span>
          <span className="themes-stock-held">{healthSub}</span>
        </div>
      </td>
      <td className="themes-scale-col">
        <StockExtensionScale
          atrFromSma50={item.atr_from_sma50}
          pctFromSma50={item.pct_from_sma50}
          thresholds={thresholds}
        />
      </td>
      <td>
        {action.isBadge ? (
          <span className="theme-badge" data-tone={action.tone}>
            {action.label}
          </span>
        ) : (
          <span className="theme-action-muted">{action.label}</span>
        )}
      </td>
      <td>
        {item.action_signal === "trim_strength" ? (
          <button
            type="button"
            className="themes-primary-btn"
            disabled={busy}
            onClick={() => onTrim(item)}
          >
            {busy ? "Logging…" : "Trim 30%"}
          </button>
        ) : (
          <button
            type="button"
            className="themes-link-btn"
            onClick={() => onInspect(item)}
          >
            Inspect →
          </button>
        )}
      </td>
    </tr>
  );
}

export function ThemeHoldsTable({
  items,
  thresholds,
  loading,
  loggingSymbol,
  onTrim,
  onInspect,
}: ThemeHoldsTableProps) {
  return (
    <section className="themes-right-stack" aria-label="Active theme holds">
      <div>
        <h2 style={{ fontSize: 16, margin: 0 }}>Active Theme Holds</h2>
        <p style={{ fontSize: 12.5, margin: "4px 0 0" }}>
          Trim partial into strength above +{thresholds.trim_min_atr.toFixed(1)} ATR. Hold your core until the theme or 50 SMA breaks.
        </p>
      </div>
      <div className="themes-panel">
        {loading ? (
          <div className="themes-empty">
            <p>Loading active theme holds…</p>
          </div>
        ) : items.length === 0 ? (
          <div className="themes-empty">
            <p>No active positions linked to tracked themes yet.</p>
          </div>
        ) : (
          <div className="themes-table-wrap">
            <table className="themes-table">
              <thead>
                <tr>
                  <th>Position</th>
                  <th>Theme Health</th>
                  <th>Distance from 50 SMA</th>
                  <th>Status</th>
                  <th>Next Step</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <HoldRow
                    key={item.symbol}
                    item={item}
                    thresholds={thresholds}
                    busy={loggingSymbol === item.symbol}
                    onTrim={onTrim}
                    onInspect={onInspect}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}
