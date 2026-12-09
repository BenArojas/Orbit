import type { CandleData, MarketInstrumentEvidence } from "@/modules/parallax/api";
import type { ChartFeedState } from "@/types/chartStream";

const easternCalendar = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit",
});

export interface MarketIndexReading {
  value: number | null;
  source: "intraday" | "close" | "unavailable";
  timestamp: number | null;
  session: string | null;
  live: boolean;
  change: { amount: number; percent: number } | null;
}

export function easternMarketDate(timestamp: number) {
  return easternCalendar.format(timestamp * 1000);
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
    };
  }
  if (validPrice(evidence?.close)) return {
    value: evidence.close, source: "close", timestamp: null, session: completedSession, live: false,
    change: dayMove(evidence.close, evidence.previous_close),
  };
  return { value: null, source: "unavailable", timestamp: null, session: null, live: false, change: null };
}
