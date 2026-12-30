import type { ThemeCoverage, ThemeStockRow, ThemeThresholds } from "@/types/themes";
import { RiskReducingButton } from "../safety";
import { actionPresentation } from "./domain/themeFormatters";

interface StockDetailPanelProps {
  stock: ThemeStockRow;
  themeName: string;
  coverage: ThemeCoverage;
  thresholds: ThemeThresholds;
  brokerConnected: boolean;
  trimming: boolean;
  refreshing: boolean;
  onLiveTrim: (stock: ThemeStockRow) => void;
  onAskAgent: (stock: ThemeStockRow, themeName: string) => void;
  onRefresh: () => void;
}

const CHART_W = 340;
const CHART_H = 112;
const CHART_PAD = 12;

function buildPath(
  values: number[],
  min: number,
  max: number,
): string {
  const denomX = Math.max(1, values.length - 1);
  const denomY = Math.max(0.01, max - min);
  return values
    .map((value, index) => {
      const x = CHART_PAD + (index / denomX) * (CHART_W - CHART_PAD * 2);
      const y = CHART_H - CHART_PAD - ((value - min) / denomY) * (CHART_H - CHART_PAD * 2);
      return `${index === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

function StockSparklineChart({
  stock,
  thresholds,
}: {
  stock: ThemeStockRow;
  thresholds: ThemeThresholds;
}) {
  const closes = stock.sparkline.closes;
  const sma50 = stock.sparkline.sma50;
  if (closes.length < 2 || sma50.length < 2) {
    return (
      <div className="themes-empty" style={{ borderRadius: 9, border: "1px solid var(--edge)" }}>
        <p>Sparkline bars pending</p>
      </div>
    );
  }
  const trimLine = sma50.map((value) => value + thresholds.trim_min_atr * stock.atr14);
  const all = [...closes, ...sma50, ...trimLine];
  const min = Math.min(...all) * 0.985;
  const max = Math.max(...all) * 1.015;

  return (
    <svg
      viewBox={`0 0 ${CHART_W} ${CHART_H}`}
      className="themes-sparkline"
      role="img"
      aria-label={`${stock.symbol} price versus 50 SMA and trim level`}
    >
      <path d={buildPath(trimLine, min, max)} fill="none" stroke="var(--warn)" strokeWidth="1.2" strokeDasharray="3 3" opacity="0.75" />
      <path d={buildPath(sma50, min, max)} fill="none" stroke="var(--ink3)" strokeWidth="1.4" opacity="0.8" />
      <path d={buildPath(closes, min, max)} fill="none" stroke="var(--ink)" strokeWidth="2" />
      <text x="10" y="18" fill="var(--ink3)" fontSize="10.5" fontFamily="var(--font-mono)">
        +{thresholds.trim_min_atr.toFixed(1)} ATR trim
      </text>
      <text x="10" y={CHART_H - 7} fill="var(--ink3)" fontSize="10.5" fontFamily="var(--font-mono)">
        50 SMA ${stock.sma50.toFixed(0)}
      </text>
    </svg>
  );
}

export function StockDetailPanel({
  stock,
  themeName,
  coverage,
  thresholds,
  brokerConnected,
  trimming,
  refreshing,
  onLiveTrim,
  onAskAgent,
  onRefresh,
}: StockDetailPanelProps) {
  const action = actionPresentation(stock.action_signal);
  const entryTop = stock.sma50 + thresholds.entry_max_atr * stock.atr14;
  const trimPrice = stock.sma50 + thresholds.trim_min_atr * stock.atr14;
  const showRefresh = coverage === "pending" || stock.sparkline.closes.length < 2;
  const held = stock.held_summary;
  const canTrim = Boolean(
    held && brokerConnected && !trimming && held.shares >= 2 && (held.plan_id || stock.conid !== null),
  );

  return (
    <section className="themes-panel themes-detail-card" aria-label={`${stock.symbol} details`}>
      <StockSparklineChart stock={stock} thresholds={thresholds} />
      <div className="themes-detail-body">
        <div className="themes-detail-top">
          <div className="themes-detail-title">
            <strong>{stock.symbol}</strong>
            <span>
              ${stock.price.toFixed(2)}
              {stock.rs_new_high ? " · RS new high" : ""}
            </span>
          </div>
          {action.isBadge ? (
            <span className="theme-badge" data-tone={action.tone}>
              {action.label}
            </span>
          ) : (
            <span className="theme-action-muted">{action.label}</span>
          )}
        </div>
        <p className="themes-detail-note">{stock.note}</p>
        <div className="themes-detail-levels">
          <span>
            Entry <strong>${stock.sma50.toFixed(0)}–${entryTop.toFixed(0)}</strong>
          </span>
          <span>
            Trim <strong>&gt; ${trimPrice.toFixed(2)}</strong>
          </span>
          <span>
            50 SMA <strong>${stock.sma50.toFixed(0)}</strong>
          </span>
        </div>
        <div className="themes-detail-actions">
          {held && (
            <RiskReducingButton
              label={trimming ? "Trimming…" : "Trim 30%"}
              disabled={!canTrim}
              onAction={() => onLiveTrim(stock)}
            />
          )}
          <button
            type="button"
            className="themes-quiet-btn"
            onClick={() => onAskAgent(stock, themeName)}
          >
            Ask Agent
          </button>
          {showRefresh && (
            <button
              type="button"
              className="themes-quiet-btn"
              disabled={refreshing}
              onClick={onRefresh}
            >
              Refresh
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
