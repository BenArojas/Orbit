import type { BentoMetricTile, BentoTone } from "@/types/agentDock";
import type {
  MarketQuoteCard,
  PlaybookCardItem,
  PlaybookRuleCheck,
  TickerTechnicalsCard,
} from "@/types/agentInlineCards";

const PLAYBOOK_NAMES: Record<string, string> = {
  lpb: "Leader Pullback",
  bo: "Breakout",
  bor: "Breakout Retest",
  ath: "All-Time High",
  orb: "Opening Range Breakout",
};

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function formatPrice(value?: number | null): string {
  return isFiniteNumber(value) ? `$${value.toFixed(2)}` : "—";
}

function formatPercent(value?: number | null): string {
  return isFiniteNumber(value) ? `${value.toFixed(2)}%` : "—";
}

function formatSpread(bid?: number | null, ask?: number | null): string {
  if (!isFiniteNumber(bid) || !isFiniteNumber(ask)) return "—";
  const spread = ask - bid;
  const mid = (ask + bid) / 2;
  if (mid <= 0) return `$${spread.toFixed(2)}`;
  return `$${spread.toFixed(2)} (${((spread / mid) * 100).toFixed(2)}%)`;
}

function formatMarketDataType(raw?: string | null): string {
  if (!raw || !raw.trim()) return "Unknown";
  return raw
    .trim()
    .split(/[_\s-]+/)
    .filter(Boolean)
    .map((part) => part[0].toUpperCase() + part.slice(1).toLowerCase())
    .join(" ");
}

function capitalizeLabel(raw?: string | null): string {
  if (!raw || !raw.trim()) return "—";
  const normalized = raw.trim().toLowerCase();
  return normalized[0].toUpperCase() + normalized.slice(1);
}

function smaComparisonTone(close?: number | null, sma?: number | null): BentoTone {
  if (!isFiniteNumber(close) || !isFiniteNumber(sma)) return "neutral";
  return close >= sma ? "up" : "down";
}

function rsPercentileTone(rs?: number | null): BentoTone {
  if (!isFiniteNumber(rs)) return "neutral";
  if (rs >= 80) return "up";
  return rs >= 60 ? "warn" : "neutral";
}

function postureTone(posture?: string | null): BentoTone {
  const normalized = posture?.trim().toLowerCase();
  if (normalized === "healthy") return "up";
  if (normalized === "selective") return "warn";
  if (normalized === "defensive") return "down";
  return "neutral";
}

function formatSmaPair(sma20?: number | null, sma50?: number | null): string {
  if (!isFiniteNumber(sma20) && !isFiniteNumber(sma50)) return "—";
  return `${formatPrice(sma20)} / ${formatPrice(sma50)}`;
}

export function buildQuoteCardTiles(card: MarketQuoteCard): BentoMetricTile[] {
  if (card.status === "unavailable" && !isFiniteNumber(card.bid) && !isFiniteNumber(card.ask)) {
    return [];
  }
  const eligibility = card.entry_data_eligible ? "Entry eligible" : "Read-only";
  const dataSublabel = card.freshness ? `${eligibility} · ${card.freshness}` : eligibility;
  return [
    { id: "bid", label: "Bid", value: formatPrice(card.bid), mono: true },
    { id: "ask", label: "Ask", value: formatPrice(card.ask), mono: true },
    { id: "spread", label: "Spread", value: formatSpread(card.bid, card.ask), mono: true },
    {
      id: "data",
      label: "Data",
      value: formatMarketDataType(card.market_data_type),
      sublabel: dataSublabel,
      tone: card.entry_data_eligible ? "up" : "warn",
    },
  ];
}

export function buildTechnicalsCardTiles(card: TickerTechnicalsCard): BentoMetricTile[] {
  if (card.status === "unavailable") return [];
  return [
    {
      id: "close",
      label: "Close",
      value: formatPrice(card.last_close),
      sublabel: card.sector_etf ?? undefined,
      mono: true,
    },
    {
      id: "sma-20-50",
      label: "20d / 50d SMA",
      value: formatSmaPair(card.sma_20, card.sma_50),
      tone: smaComparisonTone(card.last_close, card.sma_50),
      mono: true,
    },
    {
      id: "sma-200",
      label: "200d SMA",
      value: formatPrice(card.sma_200),
      tone: smaComparisonTone(card.last_close, card.sma_200),
      mono: true,
    },
    { id: "adr-20d", label: "20d ADR", value: formatPercent(card.adr_20d_pct), mono: true },
    {
      id: "rs-rank",
      label: "RS Rank",
      value: isFiniteNumber(card.rs_percentile) ? String(Math.round(card.rs_percentile)) : "—",
      tone: rsPercentileTone(card.rs_percentile),
      mono: true,
    },
    {
      id: "posture",
      label: "Posture",
      value: capitalizeLabel(card.market_posture),
      tone: postureTone(card.market_posture),
    },
  ];
}

export function playbookDisplayName(id: string): string {
  return PLAYBOOK_NAMES[id.trim().toLowerCase()] ?? id.toUpperCase();
}

export function countPassingRules(item: PlaybookCardItem): { passed: number; total: number } {
  const passed = item.rules.filter((rule) => rule.passed === true).length;
  return { passed, total: item.rules.length };
}

export function formatRuleValue(value: PlaybookRuleCheck["observed"]): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return "—";
    return Number.isInteger(value) ? String(value) : String(Number(value.toFixed(2)));
  }
  return value;
}
