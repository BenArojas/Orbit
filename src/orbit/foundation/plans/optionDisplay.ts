import type { OptionContract } from "@/types/optionPicker";
import type { MiniChainLeg, OptionChoiceCard, OptionIntentResponse } from "@/types/optionsCopilot";
import type { Draft, Sized } from "./api";

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const wholeMoney = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

export function formatOptionDate(value: string): string {
  const clean = value.trim();
  if (/^\d{8}$/.test(clean)) return `${clean.slice(0, 4)}-${clean.slice(4, 6)}-${clean.slice(6)}`;
  return clean;
}

export function formatStrategySummary(summary: string): string {
  return summary.replace(/\b(\d{4})(\d{2})(\d{2})\b/g, "$1-$2-$3");
}

export function formatUsd(value: string | number | null | undefined, whole = false): string {
  if (value == null || value === "") return "—";
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return (whole ? wholeMoney : money).format(num);
}

export function optionMidPrice(bid: number | null | undefined, ask: number | null | undefined): number | null {
  if (bid != null && ask != null && bid >= 0 && ask > 0 && ask >= bid) {
    return Math.round(((bid + ask) / 2) * 100) / 100;
  }
  return null;
}

export function legFillPrice(leg: MiniChainLeg): string | null {
  const mid = optionMidPrice(leg.bid, leg.ask);
  if (mid != null && mid > 0) return mid.toFixed(2);
  if (leg.ask != null && leg.ask > 0) return leg.ask.toFixed(2);
  if (leg.last != null && leg.last > 0) return leg.last.toFixed(2);
  return null;
}

export function buildOptionAgentPrompt(draft: Draft, picked: OptionContract | undefined, sized: Sized | undefined): string {
  const symbol = picked?.symbol || sized?.symbol || `contract ${draft.conid}`;
  const expiry = picked?.expiration ? formatOptionDate(picked.expiration) : sized?.expiry ?? "unknown expiry";
  const strike = picked?.strike ?? sized?.strike;
  const right = picked?.type ?? sized?.right ?? "";
  const quoteParts = [
    picked?.bid != null && picked?.ask != null ? `Bid $${picked.bid.toFixed(2)} / Ask $${picked.ask.toFixed(2)}` : "Live bid/ask unavailable",
    picked?.lastPrice != null ? `Last $${picked.lastPrice.toFixed(2)}` : null,
    picked?.delta != null ? `Delta ${picked.delta.toFixed(2)}` : null,
    picked?.greeks?.impliedVol != null ? `IV ${(picked.greeks.impliedVol * 100).toFixed(1)}%` : null,
  ].filter(Boolean).join(", ");
  const sizing = sized?.sizing
    ? `${sized.sizing.quantity} contract(s), planned risk $${sized.sizing.planned_risk}`
    : "not yet sized";
  return [
    `Review this long option plan for ${symbol}: ${expiry}${strike != null ? ` $${strike}` : ""} ${right}.`,
    `Quote: ${quoteParts}.`,
    `Limit premium: ${draft.entry ? `$${draft.entry}` : "not set"}, Risk budget: $${draft.risk_budget || "0"}, Horizon: ${draft.horizon}, Sizing: ${sizing}.`,
    "Assess the liquidity, breakeven move needed, theta decay risk, and whether the premium limit and sizing look reasonable.",
  ].join(" ");
}

export function buildCopilotAgentPrompt(data: OptionIntentResponse, choice: OptionChoiceCard): string {
  const { risk_card: rc, pro_details: pro } = choice;
  const greeks = [
    pro.delta != null ? `Delta ${pro.delta.toFixed(2)}` : null,
    pro.theta != null ? `Theta ${pro.theta.toFixed(2)}` : null,
    pro.iv != null ? `IV ${(pro.iv * 100).toFixed(1)}%` : null,
  ].filter(Boolean).join(", ") || "Greeks unavailable";
  return [
    `Evaluate this Options Copilot structure for ${data.underlying_symbol}: ${choice.label} (${formatStrategySummary(choice.strategy_summary)}).`,
    data.spot_price != null ? `Spot $${data.spot_price.toFixed(2)}, ${data.dte} DTE${data.expected_move != null ? `, expected move ±$${data.expected_move.toFixed(2)}` : ""}.` : "",
    `${rc.headline} Contracts: ${rc.contracts}, Cost/contract: ${formatUsd(rc.net_cost_per_contract)}, Breakeven: ${formatUsd(rc.breakeven)}.`,
    `Liquidity: ${rc.liquidity_status}${rc.liquidity_warning ? ` (${rc.liquidity_warning})` : ""}. ${greeks}.`,
    "Explain the key tradeoffs, downside risks, and whether another expiry or structure fits better.",
  ].filter(Boolean).join(" ");
}
