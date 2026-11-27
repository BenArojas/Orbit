export const chartIndicatorIds = ["ema_9", "ema_21", "sma_50", "sma_200"] as const;
export type ChartIndicatorId = (typeof chartIndicatorIds)[number];

export const indicators = {
  ema_9: { label: "9 EMA", color: "#0B9273" },
  ema_21: { label: "21 EMA", color: "#4B83F2" },
  sma_50: { label: "50 SMA", color: "#B4500B" },
  sma_200: { label: "200 SMA", color: "#BA5293" },
} satisfies Record<ChartIndicatorId, { label: string; color: string }>;
