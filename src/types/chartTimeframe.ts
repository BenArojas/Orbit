export const chartTimeframeGroups = [
  { label: "Minutes", items: [
    { value: "1min", label: "1 minute", candleLabel: "1-minute" },
    { value: "5min", label: "5 minutes", candleLabel: "5-minute" },
    { value: "15min", label: "15 minutes", candleLabel: "15-minute" },
    { value: "30min", label: "30 minutes", candleLabel: "30-minute" },
  ] },
  { label: "Hours", items: [
    { value: "1h", label: "1 hour", candleLabel: "hourly" },
    { value: "4h", label: "4 hours", candleLabel: "4-hour" },
  ] },
  { label: "Longer", items: [
    { value: "1d", label: "Daily", candleLabel: "daily" },
    { value: "1w", label: "Weekly", candleLabel: "weekly" },
    { value: "1m", label: "Monthly", candleLabel: "monthly" },
  ] },
] as const;

export type ChartTimeframe = (typeof chartTimeframeGroups)[number]["items"][number]["value"];

export function chartCandleLabel(timeframe: ChartTimeframe) {
  return chartTimeframeGroups.flatMap(({ items }) => [...items]).find(({ value }) => value === timeframe)?.candleLabel ?? timeframe;
}

export function isIntradayTimeframe(timeframe: ChartTimeframe) {
  return chartTimeframeGroups.slice(0, 2).some(({ items }) => items.some(({ value }) => value === timeframe));
}
