import type { AnalyticsCellValue, AnalyticsChartSpec, AnalyticsColumnFormat } from "@/types/agentInlineCards";

export interface ChartDatum {
  label: string;
  value: number;
  formatted: string;
}

export function formatAnalyticsCell(
  value: AnalyticsCellValue | undefined,
  format: AnalyticsColumnFormat,
): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number" && Number.isFinite(value)) {
    if (format === "r_multiple") return `${value >= 0 ? "+" : ""}${value.toFixed(2)}R`;
    if (format === "usd") return `${value < 0 ? "-" : ""}$${Math.abs(value).toFixed(2)}`;
    if (format === "percent") {
      const pct = Math.abs(value) <= 1 ? value * 100 : value;
      return `${pct.toFixed(1)}%`;
    }
    return Number.isInteger(value) ? String(value) : value.toFixed(2);
  }
  return String(value);
}

export function isNumericFormat(format: AnalyticsColumnFormat): boolean {
  return format === "number" || format === "r_multiple" || format === "percent" || format === "usd";
}

export function extractChartSeries(
  rows: readonly Record<string, AnalyticsCellValue>[],
  chart: AnalyticsChartSpec,
): ChartDatum[] {
  const out: ChartDatum[] = [];
  for (const row of rows) {
    const rawY = row[chart.y_key];
    if (rawY === null || rawY === undefined || rawY === "" || typeof rawY === "boolean") continue;
    const numY = typeof rawY === "number" ? rawY : Number(rawY);
    if (!Number.isFinite(numY)) continue;
    const rawX = row[chart.x_key];
    const label = rawX === null || rawX === undefined ? "—" : String(rawX);
    out.push({
      label: label.length > 14 ? `${label.slice(0, 13)}…` : label,
      value: numY,
      formatted: formatAnalyticsCell(numY, chart.y_format),
    });
  }
  return out;
}
