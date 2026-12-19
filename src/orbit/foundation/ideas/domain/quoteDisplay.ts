import type { PriceObservation } from "@/types/marketScanner";

export function quoteDisplay(price: PriceObservation | null, connected: boolean) {
  if (!connected) return { last: null, label: "Quote unavailable" };
  if (!price) return { last: null, label: "Price pending" };
  if (price.state === "stale") return { last: null, label: "Quote stale" };
  if (price.state === "missing" || price.last === null) return { last: null, label: "Quote missing" };
  return { last: price.last, label: price.state === "delayed" ? "Delayed" : null };
}
