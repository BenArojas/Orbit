import type { HoldingSide } from "@/types/holdingsAnalytics";

export function HoldingSideBadge({ side }: { side: HoldingSide }) {
  const label = side === "short" ? "Short" : side === "long" ? "Long" : "Flat";
  return <span className="holding-side" data-side={side}>{label}</span>;
}
