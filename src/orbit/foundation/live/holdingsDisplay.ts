import type { LiveHolding } from "./api";

export type ViewMode = "list" | "treemap" | "leaders";
export type LeaderSort = "pct" | "gain" | "size";

export function pctLabel(pct: number | null) {
  if (pct == null || !Number.isFinite(pct)) return "Unavailable";
  return `${pct >= 0 ? "+" : "-"}${Math.abs(pct).toFixed(1)}%`;
}

export function boxColor(pct: number | null) {
  const val = pct ?? 0;
  const strength = Math.round(16 + Math.min(1, Math.abs(val) / 40) * 44);
  return `color-mix(in srgb, ${val >= 0 ? "var(--up)" : "var(--down)"} ${strength}%, var(--card))`;
}

export function sortLeaders(holdings: LiveHolding[], sort: LeaderSort): LiveHolding[] {
  const keyFn = (h: LiveHolding) => (
    sort === "pct" ? (h.unrealized_pct ?? -Infinity)
      : sort === "gain" ? Number(h.unrealized_pnl ?? "-999999999")
        : Number(h.market_value ?? "0")
  );
  return [...holdings].sort((a, b) => keyFn(b) - keyFn(a));
}
