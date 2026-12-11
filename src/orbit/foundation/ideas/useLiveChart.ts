import { useEffect, useState } from "react";
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/sidecarClient";
import { supportsChartStream, type ChartFeedState, type ChartStreamBar, type LiveChartTimeframe } from "@/types/chartStream";
import type { ChartTimeframe } from "@/types/chartTimeframe";
import { ideasApi, ideasChartKey, type ChartEvidence } from "./api";

type Display = { key: string; state: ChartFeedState; bars: ChartStreamBar[] };
const EMPTY_BARS: ChartStreamBar[] = [];
const MAX_CACHED_STREAMS = 12;
const MAX_CACHED_SEED_BARS = 4;
const latestBarsCache = new Map<string, ChartStreamBar[]>();

function readCachedBars(key: string): ChartStreamBar[] | undefined {
  const hit = latestBarsCache.get(key);
  if (!hit) return undefined;
  latestBarsCache.delete(key);
  latestBarsCache.set(key, hit);
  return hit;
}

function writeCachedBars(key: string, bars: ChartStreamBar[]) {
  if (!bars.length) return;
  latestBarsCache.delete(key);
  latestBarsCache.set(key, bars.slice(-MAX_CACHED_SEED_BARS));
  if (latestBarsCache.size > MAX_CACHED_STREAMS) {
    const oldest = latestBarsCache.keys().next().value;
    if (oldest !== undefined) latestBarsCache.delete(oldest);
  }
}
const terminalCodes = [401, 403, 404, 422];
const chartKey = (conid: number, timeframe: ChartTimeframe) => `${conid}:${timeframe}`;

function mergeBar(bars: ChartStreamBar[], event: ChartStreamBar) {
  const next = new Map(bars.map((bar) => [bar.candle.time, bar]));
  if (!next.get(event.candle.time)?.complete || event.complete) next.set(event.candle.time, event);
  return [...next.values()].sort((a, b) => a.candle.time - b.candle.time).slice(-512);
}

function subscribeToChart(conid: number, timeframe: LiveChartTimeframe, client: QueryClient,
  publish: (state: ChartFeedState, bar?: ChartStreamBar) => void, refreshOnUpdate: boolean) {
  const controller = new AbortController();
  const { signal } = controller;
  const queryKey = ideasChartKey(conid, timeframe);
  let retry: ReturnType<typeof setTimeout> | undefined;
  let refresh: ReturnType<typeof setTimeout> | undefined;
  let delay = 2_000;
  let recovery = false;

  const refreshHistory = () => {
    clearTimeout(refresh);
    refresh = setTimeout(() => { if (!signal.aborted) void client.invalidateQueries({ queryKey }); }, 250);
  };

  async function connect() {
    let nextOpen: number | null = null;
    let closed = false;
    try {
      for await (const event of ideasApi.chartStream(conid, timeframe, signal)) {
        if (signal.aborted) return;
        if (event.conid !== conid || event.timeframe !== timeframe) continue;
        if (event.type === "status") {
          closed = event.state === "closed";
          nextOpen = event.retryAt;
          break;
        }
        const candles = client.getQueryData<ChartEvidence>(queryKey)?.candles;
        const latest = candles?.[candles.length - 1]?.time ?? 0;
        if (refreshOnUpdate && (recovery || (event.complete && event.candle.time > latest))) refreshHistory();
        recovery = false;
        delay = 2_000;
        publish("updating", event);
      }
    } catch (error) {
      if (error instanceof ApiError && terminalCodes.includes(error.status)) {
        if (!signal.aborted) publish("unavailable");
        return;
      }
    }
    if (signal.aborted) return;
    publish(closed ? "closed" : "unavailable");
    if (closed && nextOpen === null) return;
    recovery = true;
    retry = setTimeout(() => void connect(), nextOpen === null ? delay : Math.max(250, nextOpen - Date.now()));
    delay = Math.min(30_000, delay * 2);
  }

  void connect();
  return () => { controller.abort(); clearTimeout(retry); clearTimeout(refresh); };
}

export function useLiveChart(conid: number, timeframe: ChartTimeframe, refreshOnUpdate = true) {
  const client = useQueryClient();
  const key = chartKey(conid, timeframe);
  const [display, setDisplay] = useState<Display | undefined>(() => {
    const cached = conid > 0 ? readCachedBars(key) : undefined;
    return cached ? { key, state: "connecting", bars: cached } : undefined;
  });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (conid <= 0 || !supportsChartStream(timeframe)) return;
    setDisplay((prior) => ({ key, state: "connecting", bars: prior?.key === key ? prior.bars : (readCachedBars(key) ?? EMPTY_BARS) }));
    return subscribeToChart(conid, timeframe, client, (state, bar) => {
      setDisplay((prior) => {
        const bars = prior?.key === key ? prior.bars : (readCachedBars(key) ?? EMPTY_BARS);
        const nextBars = bar ? mergeBar(bars, bar) : bars;
        writeCachedBars(key, nextBars);
        return { key, state, bars: nextBars };
      });
    }, refreshOnUpdate);
  }, [client, conid, timeframe, key, refreshOnUpdate, attempt]);
  const current = display?.key === key ? display : { state: "connecting" as const, bars: (conid > 0 ? readCachedBars(key) : undefined) ?? EMPTY_BARS };
  return { ...current, retry: () => setAttempt((value) => value + 1) };
}
