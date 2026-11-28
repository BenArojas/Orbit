import { useEffect, useMemo, useRef } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { ChartStreamBar } from "@/types/chartStream";
import { isIntradayTimeframe, type ChartTimeframe } from "@/types/chartTimeframe";
import type { ComparisonSnapshot } from "@/types/strengthCompare";
import { ideasApi } from "./api";
import { strengthBars } from "./strengthComparison";
import { useLiveChart } from "./useLiveChart";

const latestTime = (bars: ChartStreamBar[]) => bars[bars.length - 1]?.candle.time ?? 0;

function useStrengthFeeds(snapshot: ComparisonSnapshot | undefined, timeframe: ChartTimeframe) {
  const active = isIntradayTimeframe(timeframe) ? snapshot : undefined;
  const stockId = active?.stock.conid ?? 0;
  const marketId = active?.market.conid ?? 0;
  const sectorId = active?.sector.conid ?? 0;
  const stock = useLiveChart(stockId, timeframe, false);
  const second = useLiveChart(marketId === stockId ? 0 : marketId, timeframe, false);
  const third = useLiveChart(sectorId === stockId || sectorId === marketId ? 0 : sectorId, timeframe, false);
  return { stock, market: marketId === stockId ? stock : second, sector: sectorId === stockId ? stock : sectorId === marketId ? second : third };
}

export function useStrengthComparison(conid: number, timeframe: ChartTimeframe) {
  const query = useQuery({
    queryKey: ["ideas", "strength", conid, timeframe],
    queryFn: ({ signal }) => ideasApi.comparisonSnapshot(conid, timeframe, signal),
    placeholderData: keepPreviousData,
    staleTime: 15_000,
    retry: false,
  });
  const snapshot = query.isPlaceholderData ? undefined : query.data;
  const { stock, market, sector } = useStrengthFeeds(snapshot, timeframe);
  const window = snapshot?.session;
  const latest = Math.max(latestTime(stock.bars), latestTime(market.bars), latestTime(sector.bars));
  const rollover = window && latest >= window.close;
  const { refetch, isFetching } = query;
  const rolloverAttempt = useRef<string | undefined>(undefined);
  useEffect(() => {
    const key = window ? `${conid}:${timeframe}:${window.date}` : undefined;
    if (rollover && !isFetching && rolloverAttempt.current !== key) {
      rolloverAttempt.current = key;
      void refetch();
    }
  }, [conid, timeframe, window, rollover, isFetching, refetch]);
  const display = useMemo(() => snapshot && {
    snapshot,
    stock: strengthBars(snapshot.stock, stock.bars, snapshot.session),
    market: strengthBars(snapshot.market, market.bars, snapshot.session),
    sector: strengthBars(snapshot.sector, sector.bars, snapshot.session),
  }, [snapshot, stock.bars, market.bars, sector.bars]);
  const lastDisplay = useRef<typeof display>(undefined);
  useEffect(() => { if (display) lastDisplay.current = display; }, [display]);
  return { query, display: display ?? lastDisplay.current, stockFeed: stock.state, marketFeed: market.state, sectorFeed: sector.state };
}
