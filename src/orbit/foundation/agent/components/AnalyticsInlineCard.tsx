import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type {
  AnalyticsChartSpec,
  ReviewAnalyticsCard as ReviewAnalyticsCardModel,
} from "@/types/agentInlineCards";
import {
  extractChartSeries,
  formatAnalyticsCell,
  isNumericFormat,
  type ChartDatum,
} from "../domain/analyticsFormat";

interface AnalyticsInlineCardProps {
  card: ReviewAnalyticsCardModel;
}

function BarChartSvg({ data, chart }: { data: readonly ChartDatum[]; chart: AnalyticsChartSpec }) {
  const maxAbs = Math.max(...data.map((d) => Math.abs(d.value)), 1);
  const signed = chart.y_format === "r_multiple" || chart.y_format === "usd";
  return (
    <div className="agent-analytics-bars" role="img" aria-label={`${chart.y_label} bar chart`}>
      {data.map((d, idx) => {
        const pct = Math.max(4, Math.round((Math.abs(d.value) / maxAbs) * 100));
        const tone = signed ? (d.value >= 0 ? "up" : "down") : "accent";
        return (
          <div key={`${d.label}-${idx}`} className="agent-analytics-bar-row">
            <span className="agent-analytics-bar-label" title={d.label}>{d.label}</span>
            <div className="agent-analytics-bar-track">
              <div className="agent-analytics-bar-fill" data-tone={tone} style={{ width: `${pct}%` }} />
            </div>
            <span className="agent-analytics-bar-val">{d.formatted}</span>
          </div>
        );
      })}
    </div>
  );
}

function LineChartSvg({ data, chart }: { data: readonly ChartDatum[]; chart: AnalyticsChartSpec }) {
  const width = 320;
  const height = 112;
  const padX = 12;
  const padY = 14;
  const values = data.map((d) => d.value);
  const minVal = Math.min(...values, 0);
  const maxVal = Math.max(...values, 0);
  const span = maxVal - minVal || 1;
  const toX = (i: number) =>
    data.length <= 1 ? width / 2 : padX + (i / (data.length - 1)) * (width - padX * 2);
  const toY = (v: number) => height - padY - ((v - minVal) / span) * (height - padY * 2);
  const points = data.map((d, i) => `${toX(i).toFixed(1)},${toY(d.value).toFixed(1)}`).join(" ");
  const zeroY = toY(0);
  return (
    <div className="agent-analytics-line-wrap">
      <svg
        className="agent-analytics-line-svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`${chart.y_label} line chart`}
      >
        <line x1={padX} y1={zeroY} x2={width - padX} y2={zeroY} className="agent-analytics-axis" />
        <polyline fill="none" points={points} className="agent-analytics-line-path" />
        {data.map((d, i) => (
          <circle key={`${d.label}-${i}`} cx={toX(i)} cy={toY(d.value)} r={3} className="agent-analytics-line-dot">
            <title>{`${d.label}: ${d.formatted}`}</title>
          </circle>
        ))}
      </svg>
      <div className="agent-analytics-line-labels">
        <span>{data[0]?.label}</span>
        <span>{data[data.length - 1]?.label}</span>
      </div>
    </div>
  );
}

function AnalyticsTable({ card }: { card: ReviewAnalyticsCardModel }) {
  return (
    <div className="agent-analytics-table-wrap">
      <table className="agent-analytics-table">
        <thead>
          <tr>
            {card.columns.map((col) => (
              <th key={col.key} data-numeric={isNumericFormat(col.format) || undefined}>
                {col.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {card.rows.map((row, idx) => (
            <tr key={idx}>
              {card.columns.map((col) => (
                <td key={col.key} data-numeric={isNumericFormat(col.format) || undefined}>
                  {formatAnalyticsCell(row[col.key], col.format)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function AnalyticsInlineCard({ card }: AnalyticsInlineCardProps) {
  const [mode, setMode] = useState<"chart" | "table">(
    card.chart && card.view !== "table" ? "chart" : "table",
  );
  const series = card.chart ? extractChartSeries(card.rows, card.chart) : [];
  const canChart = Boolean(card.chart && series.length >= 2);
  const showingChart = canChart && mode === "chart";

  return (
    <section
      className="agent-inline-card agent-analytics-card"
      aria-label={`Review analytics: ${card.title}`}
    >
      <header className="agent-inline-card-head">
        <div className="agent-inline-card-title">
          <span className="agent-inline-card-symbol">{card.title}</span>
          <span className="agent-inline-card-kind">
            {card.row_count} row{card.row_count === 1 ? "" : "s"}
            {card.truncated ? " (capped)" : ""}
          </span>
        </div>
        {canChart && (
          <Button
            type="button"
            className="agent-analytics-toggle"
            onClick={() => setMode((m) => (m === "chart" ? "table" : "chart"))}
          >
            {showingChart ? "Table" : "Chart"}
          </Button>
        )}
      </header>
      {card.rows.length === 0 ? (
        <p className="agent-rag-empty">{card.note || "No matching Review rows found."}</p>
      ) : showingChart && card.chart ? (
        card.chart.kind === "line" ? (
          <LineChartSvg data={series} chart={card.chart} />
        ) : (
          <BarChartSvg data={series} chart={card.chart} />
        )
      ) : (
        <AnalyticsTable card={card} />
      )}
      {card.sql && (
        <details className="agent-analytics-sql">
          <summary>View SQL</summary>
          <pre><code>{card.sql}</code></pre>
        </details>
      )}
    </section>
  );
}
