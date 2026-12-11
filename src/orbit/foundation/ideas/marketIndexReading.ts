import type { CandleData, MarketExtendedQuote, MarketInstrumentEvidence } from "@/modules/parallax/api";
import type { ChartFeedState } from "@/types/chartStream";

const easternCalendar = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit",
});
const easternParts = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false,
});

export interface MarketIndexReading {
  value: number | null;
  source: "intraday" | "close" | "pending" | "unavailable";
  timestamp: number | null;
  session: string | null;
  live: boolean;
  change: { amount: number; percent: number } | null;
  extended: MarketExtendedQuote | null;
}

export function easternMarketDate(timestamp: number) {
  return easternCalendar.format(timestamp * 1000);
}

export function inExtendedHoursWindow(now = new Date()): boolean {
  const parts = Object.fromEntries(easternParts.formatToParts(now).map((part) => [part.type, part.value]));
  if (parts.weekday === "Sat" || parts.weekday === "Sun") return false;
  const minutes = Number(parts.hour) * 60 + Number(parts.minute);
  return (minutes >= 240 && minutes < 570) || (minutes >= 960 && minutes < 1200);
}

function validPrice(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

function dayMove(value: number, base: number | null | undefined) {
  if (!validPrice(base)) return null;
  const amount = value - base;
  return { amount, percent: amount / base };
}

export function marketIndexReading(
  evidence: MarketInstrumentEvidence | undefined, candle: CandleData | undefined,
  expectedSession: string | null, feed: ChartFeedState, today: string,
  marketOpen = false,
): MarketIndexReading {
  const completedSession = evidence?.session_date ?? null;
  const lastBarTime = candle && new Date(candle.time * 1000).getTime();
  const lastBarSession = lastBarTime !== undefined && Number.isFinite(lastBarTime) ? easternMarketDate(lastBarTime / 1000) : null;
  const newerBar = lastBarSession && (!completedSession || lastBarSession > completedSession);
  const updatingInSession = feed === "updating" && lastBarSession === completedSession;
  if (candle && validPrice(candle.close) && lastBarSession && lastBarSession <= today && (newerBar || updatingInSession)) {
    const base = completedSession === lastBarSession ? evidence?.previous_close
      : completedSession && completedSession === expectedSession && lastBarSession === today ? evidence?.close : null;
    return {
      value: candle.close, source: "intraday", timestamp: candle.time, session: lastBarSession,
      live: feed === "updating" && lastBarSession === today,
      change: dayMove(candle.close, base),
      extended: null,
    };
  }
  // Avoid flashing the prior completed-session close while the regular-hours live feed connects.
  if (marketOpen && feed === "connecting") {
    return { value: null, source: "pending", timestamp: null, session: null, live: false, change: null, extended: null };
  }
  if (validPrice(evidence?.close)) {
    const extended = !marketOpen && evidence.extended && validPrice(evidence.extended.price) ? evidence.extended : null;
    return {
      value: evidence.close, source: "close", timestamp: null, session: completedSession, live: false,
      change: dayMove(evidence.close, evidence.previous_close),
      extended,
    };
  }
  return { value: null, source: "unavailable", timestamp: null, session: null, live: false, change: null, extended: null };
}
