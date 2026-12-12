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
  if (leg.bid != null && leg.bid >= 0 && leg.ask != null && leg.ask > 0) return leg.ask.toFixed(2);
  return null;
}

export function miniLegToContractPreview(
  leg: MiniChainLeg,
  underlyingConid: number,
  symbol: string,
  expiration: string,
  strike: number,
): OptionContract {
  const pro = leg.pro_details;
  const hasGreeks = [pro.delta, pro.gamma, pro.theta, pro.vega, pro.iv].every((v) => v != null);
  return {
    contractId: leg.conid,
    underlyingConid,
    expiration,
    strike,
    right: leg.right,
    type: leg.right === "C" ? "call" : "put",
    symbol,
    lastPrice: leg.last,
    bid: leg.bid,
    ask: leg.ask,
    volume: leg.volume,
    delta: pro.delta,
    bidSize: null,
    askSize: null,
    greeks: pro.iv != null || pro.delta != null
      ? { delta: pro.delta, gamma: pro.gamma, theta: pro.theta, vega: pro.vega, impliedVol: pro.iv }
      : null,
    greeks_status: hasGreeks ? "available" : "unavailable",
    market_data_type: leg.liquidity_status === "unavailable" ? "unavailable" : "live",
    freshness: "unknown",
  };
}

export function buildOptionAgentPrompt(draft: Draft, picked: OptionContract | undefined, sized: Sized | undefined): string {
  const sizing = sized?.sizing
    ? `${sized.sizing.quantity} contract(s), planned risk $${sized.sizing.planned_risk}`
    : "not yet sized";
  if (draft.instrument === "option_spread" && draft.spread) {
    const sp = draft.spread;
    const spreadLabel = sp.spread_type === "bull_call" ? "Bull Call" : "Bear Put";
    return [
      `Review this vertical debit spread plan for ${sp.underlying_symbol}: ${formatOptionDate(sp.expiry)} $${sp.long_strike}/$${sp.short_strike} ${spreadLabel} Spread.`,
      `Net debit limit: ${draft.entry ? `$${draft.entry}` : "not set"}, Risk budget: $${draft.risk_budget || "0"}, Horizon: ${draft.horizon}, Sizing: ${sizing}.`,
      "Assess the risk/reward ratio, breakeven move needed, liquidity, and whether the debit limit and sizing look reasonable.",
    ].join(" ");
  }
  const matchingPicked = picked && picked.contractId === draft.conid ? picked : undefined;
  const symbol = matchingPicked?.symbol || sized?.symbol || `contract ${draft.conid}`;
  const expiry = matchingPicked?.expiration ? formatOptionDate(matchingPicked.expiration) : sized?.expiry ?? "unknown expiry";
  const strike = matchingPicked?.strike ?? sized?.strike;
  const right = matchingPicked?.type ?? sized?.right ?? "";
  const quoteParts = [
    matchingPicked?.bid != null && matchingPicked?.ask != null ? `Bid $${matchingPicked.bid.toFixed(2)} / Ask $${matchingPicked.ask.toFixed(2)}` : "Live bid/ask unavailable",
    matchingPicked?.lastPrice != null ? `Last $${matchingPicked.lastPrice.toFixed(2)}` : null,
    matchingPicked?.delta != null ? `Delta ${matchingPicked.delta.toFixed(2)}` : null,
    matchingPicked?.greeks?.impliedVol != null ? `IV ${(matchingPicked.greeks.impliedVol * 100).toFixed(1)}%` : null,
  ].filter(Boolean).join(", ");
  return [
    `Review this long option plan for ${symbol}: ${expiry}${strike != null ? ` $${strike}` : ""} ${right}.`,
    `Quote: ${quoteParts}.`,
    `Limit premium: ${draft.entry ? `$${draft.entry}` : "not set"}, Risk budget: $${draft.risk_budget || "0"}, Horizon: ${draft.horizon}, Sizing: ${sizing}.`,
    "Assess the liquidity, breakeven move needed, theta decay risk, and whether the premium limit and sizing look reasonable.",
  ].join(" ");
}

export function buildCopilotAgentPrompt(data: OptionIntentResponse, choice: OptionChoiceCard): string {
  const { risk_card: rc, pro_details: pro } = choice;
  const unquoted = rc.liquidity_status === "unavailable";
  const greeks = [
    pro.delta != null ? `Delta ${pro.delta.toFixed(2)}` : null,
    pro.theta != null ? `Theta ${pro.theta.toFixed(2)}` : null,
    pro.iv != null ? `IV ${(pro.iv * 100).toFixed(1)}%` : null,
  ].filter(Boolean).join(", ") || "Greeks unavailable";
  const metricsText = unquoted
    ? "Contracts, cost per contract, and breakeven are unavailable without live bid/ask quotes."
    : `Contracts: ${rc.contracts}, Cost/contract: ${formatUsd(rc.net_cost_per_contract)}, Breakeven: ${formatUsd(rc.breakeven)}.`;
  return [
    `Evaluate this Options Copilot structure for ${data.underlying_symbol}: ${choice.label} (${formatStrategySummary(choice.strategy_summary)}).`,
    data.spot_price != null ? `Spot ${formatUsd(data.spot_price)}, ${data.dte} DTE${data.expected_move != null ? `, expected move ±${formatUsd(data.expected_move)}` : ""}.` : "",
    `${rc.headline} ${metricsText}`,
    `Liquidity: ${rc.liquidity_status}${rc.liquidity_warning ? ` (${rc.liquidity_warning})` : ""}. ${greeks}.`,
    "Explain the key tradeoffs, downside risks, and whether another expiry or structure fits better.",
  ].filter(Boolean).join(" ");
}
