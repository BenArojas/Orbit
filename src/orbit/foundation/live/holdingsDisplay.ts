import type { HoldingPnlGroups, HoldingPnlPeriod, HoldingsExposureData, HoldingSide } from "@/types/holdingsAnalytics";
import type { LiveHolding } from "./api";

const plainMoney = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const signedMoney = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", signDisplay: "exceptZero" });

export function holdingNumber(value: string | number | null | undefined): number | null {
  if (value == null || (typeof value === "string" && !value.trim())) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function holdingMoney(value: number | null, signed = false): string {
  if (value == null || !Number.isFinite(value)) return "Unavailable";
  return (signed ? signedMoney : plainMoney).format(value).replace(/^-/, "−");
}

export function holdingSide(quantity: number): HoldingSide {
  return quantity > 0 ? "long" : quantity < 0 ? "short" : "flat";
}

export function pctLabel(pct: number | null) {
  if (pct == null || !Number.isFinite(pct)) return "Unavailable";
  return `${pct > 0 ? "+" : pct < 0 ? "−" : ""}${Math.abs(pct).toFixed(1)}%`;
}

export function measureHoldingsExposure(holdings: readonly LiveHolding[]): HoldingsExposureData {
  const positions = holdings.map((holding) => ({ holding, marketValue: holdingNumber(holding.market_value) }));
  let valuedCount = 0;
  let long = 0;
  let short = 0;
  for (const { marketValue } of positions) {
    if (marketValue == null) continue;
    valuedCount += 1;
    if (marketValue >= 0) long += marketValue;
    else short += Math.abs(marketValue);
  }
  const gross = long + short;
  const rows = positions.map((position) => ({
    ...position,
    grossShare: gross > 0 && position.marketValue != null ? Math.abs(position.marketValue) / gross : null,
  })).sort((a, b) => (b.grossShare ?? -1) - (a.grossShare ?? -1));
  return { rows, valuedCount, gross: valuedCount ? gross : null,
    long: valuedCount ? long : null, short: valuedCount ? short : null, net: valuedCount ? long - short : null };
}

export function groupHoldingPnl(holdings: readonly LiveHolding[], period: HoldingPnlPeriod): HoldingPnlGroups {
  const groups: HoldingPnlGroups = { gains: [], losses: [], flat: [], unavailable: [], net: null };
  for (const holding of holdings) {
    const value = holdingNumber(period === "today" ? holding.daily_pnl : holding.unrealized_pnl);
    const row = { holding, value };
    if (value == null) {
      groups.unavailable.push(row);
      continue;
    }
    groups.net = (groups.net ?? 0) + value;
    if (value > 0) groups.gains.push(row);
    else if (value < 0) groups.losses.push(row);
    else groups.flat.push(row);
  }
  groups.gains.sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
  groups.losses.sort((a, b) => (a.value ?? 0) - (b.value ?? 0));
  return groups;
}
