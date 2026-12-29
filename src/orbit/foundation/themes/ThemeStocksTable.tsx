import type { ThemeCoverage, ThemeStockRow, ThemeThresholds } from "@/types/themes";
import { actionPresentation } from "./domain/themeFormatters";
import { StockExtensionScale } from "./StockExtensionScale";

export type StockFilterMode = "all" | "actionable" | "holds";

interface ThemeStocksTableProps {
  stocks: ThemeStockRow[];
  coverage: ThemeCoverage;
  missingSymbols: string[];
  thresholds: ThemeThresholds;
  filter: StockFilterMode;
  selectedSymbol: string | null;
  refreshing: boolean;
  loading?: boolean;
  onFilterChange: (filter: StockFilterMode) => void;
  onSelectStock: (symbol: string) => void;
  onRefreshTheme: () => void;
}

const FILTER_OPTIONS: { key: StockFilterMode; label: string }[] = [
  { key: "all", label: "All" },
  { key: "actionable", label: "Actionable only" },
  { key: "holds", label: "My holds" },
];

export function filterThemeStocks(
  stocks: ThemeStockRow[],
  filter: StockFilterMode,
): ThemeStockRow[] {
  if (filter === "holds") return stocks.filter((stock) => stock.held_summary !== null);
  if (filter === "actionable") {
    return stocks.filter((stock) => actionPresentation(stock.action_signal).isBadge);
  }
  return stocks;
}

function heldLabel(stock: ThemeStockRow): string | null {
  const held = stock.held_summary;
  if (!held) return null;
  const pct =
    held.remaining_pct_estimate !== null
      ? `Core ${Math.round(held.remaining_pct_estimate)}%`
      : `${held.shares} sh`;
  return pct;
}

function StockTableRow({
  stock,
  selected,
  thresholds,
  onSelect,
}: {
  stock: ThemeStockRow;
  selected: boolean;
  thresholds: ThemeThresholds;
  onSelect: () => void;
}) {
  const action = actionPresentation(stock.action_signal);
  const held = heldLabel(stock);
  const subParts = [stock.name, stock.setup_tag].filter(Boolean).join(" · ");

  return (
    <tr
      className={`is-selectable${selected ? " is-selected" : ""}`}
      aria-selected={selected}
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelect();
        }
      }}
    >
      <td>
        <div className="themes-stock-cell">
          <div className="themes-stock-line">
            <span className="themes-stock-symbol">{stock.symbol}</span>
            {held && <span className="themes-stock-held">· {held}</span>}
          </div>
          <span className="themes-stock-sub">{subParts}</span>
        </div>
      </td>
      <td className="themes-rs-cell">
        <span>{Math.round(stock.rs_percentile)}</span>
        {stock.rs_new_high && (
          <span className="themes-rs-nh" title="RS line at new high before price">
            ↗
          </span>
        )}
      </td>
      <td className="themes-scale-col">
        <StockExtensionScale
          atrFromSma50={stock.atr_from_sma50}
          pctFromSma50={stock.pct_from_sma50}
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
    </tr>
  );
}

function PendingStocksNotice({
  missingCount,
  refreshing,
  onRefreshTheme,
}: {
  missingCount: number;
  refreshing: boolean;
  onRefreshTheme: () => void;
}) {
  const detail =
    missingCount > 0
      ? `Market bars are missing for ${missingCount} symbol${missingCount === 1 ? "" : "s"}.`
      : "No cached daily bars yet for this theme.";
  return (
    <div className="themes-empty">
      <p>{detail}</p>
      <button
        type="button"
        className="themes-primary-btn"
        disabled={refreshing}
        onClick={onRefreshTheme}
      >
        {refreshing ? "Refreshing…" : "Refresh Bars (TWS)"}
      </button>
    </div>
  );
}

export function ThemeStocksTable({
  stocks,
  coverage,
  missingSymbols,
  thresholds,
  filter,
  selectedSymbol,
  refreshing,
  loading = false,
  onFilterChange,
  onSelectStock,
  onRefreshTheme,
}: ThemeStocksTableProps) {
  const visible = filterThemeStocks(stocks, filter);
  const showPending = stocks.length === 0 && (coverage === "pending" || missingSymbols.length > 0);

  return (
    <section className="themes-panel" aria-label="Leading stocks">
      <div className="themes-table-headbar">
        <h2>Leading Stocks</h2>
        <div className="themes-filters" role="group" aria-label="Filter stocks">
          {FILTER_OPTIONS.map((option) => (
            <button
              key={option.key}
              type="button"
              className="themes-link-btn"
              aria-pressed={filter === option.key}
              onClick={() => onFilterChange(option.key)}
            >
              {option.label}
            </button>
          ))}
        </div>
      </div>
      {loading ? (
        <div className="themes-empty">
          <p>Loading leading stocks…</p>
        </div>
      ) : showPending ? (
        <PendingStocksNotice
          missingCount={missingSymbols.length}
          refreshing={refreshing}
          onRefreshTheme={onRefreshTheme}
        />
      ) : visible.length === 0 ? (
        <div className="themes-empty">
          <p>No stocks match this filter.</p>
        </div>
      ) : (
        <div className="themes-table-wrap">
          <table className="themes-table">
            <thead>
              <tr>
                <th>Stock</th>
                <th>RS</th>
                <th>Distance from 50 SMA</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((stock) => (
                <StockTableRow
                  key={stock.symbol}
                  stock={stock}
                  selected={stock.symbol === selectedSymbol}
                  thresholds={thresholds}
                  onSelect={() => onSelectStock(stock.symbol)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
