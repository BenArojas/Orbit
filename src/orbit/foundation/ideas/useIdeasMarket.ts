import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { usePaperBrokerStatus } from "@/hooks/usePaperBrokerConnection";
import { parallaxApi, type MarketAssessmentResponse } from "@/modules/parallax/api";
import { analysisKey } from "./api";
import { easternMarketDate, inExtendedHoursWindow, marketIndexReading } from "./marketIndexReading";
import { useLiveChart } from "./useLiveChart";
import { useAutomaticPublishedLeadersRefresh } from "./usePublishedLeadersRefresh";

const marketKey = ["ideas", "market"] as const;
const recoveryInterval = 60_000;
let lastObservedConnection: IdeasConnection | undefined;

export type IdeasConnection = "checking" | "connected" | "disconnected" | "unavailable";

function refreshInterval(market?: MarketAssessmentResponse) {
  const due = Date.parse(market?.next_reconcile_at ?? "");
  if (!Number.isFinite(due)) return recoveryInterval;
  const wait = Math.max(5_000, due - Date.now());
  if (!market?.market_open && inExtendedHoursWindow()) return Math.min(wait, recoveryInterval);
  return market?.status === "complete" ? wait : Math.min(wait, recoveryInterval);
}

function useMarketIndex(symbol: string, name: string, market: MarketAssessmentResponse | undefined, enabled: boolean) {
  const evidence = market?.indices.find((item) => item.symbol === symbol);
  const feed = useLiveChart(enabled ? evidence?.conid ?? 0 : 0, "1min", false);
  const latest = feed.bars[feed.bars.length - 1];
  const now = Date.now();
  const today = easternMarketDate(now / 1000);
  const reconcileBy = Date.parse(market?.next_reconcile_at ?? "");
  const expectedSession = reconcileBy > now ? market?.expected_session ?? null : null;
  return {
    symbol, name: evidence?.name ?? name, feed: feed.state,
    reading: marketIndexReading(evidence, latest?.candle, expectedSession, feed.state, today, enabled && !!evidence?.conid && (market?.market_open ?? false)),
  };
}

function useMarketReconciliation(connection: IdeasConnection, visible: boolean, market: MarketAssessmentResponse | undefined) {
  const client = useQueryClient();
  const evidence = useRef<string | undefined>(undefined);
  const signature = market?.evidence_session ? `${market.evidence_session}:${market.posture}:${market.status}` : "";
  useEffect(() => {
    if (!visible && connection === "connected") return;
    const reconnect = connection === "connected" && lastObservedConnection !== undefined && lastObservedConnection !== "connected";
    lastObservedConnection = connection;
    if (!reconnect) return;
    void client.invalidateQueries({ queryKey: marketKey }, { cancelRefetch: false }).then(() =>
      client.invalidateQueries({ queryKey: analysisKey }, { cancelRefetch: false }));
  }, [client, connection, visible]);
  useEffect(() => {
    if (!visible || connection !== "connected" || !signature) return;
    if (evidence.current && evidence.current !== signature) {
      void client.invalidateQueries({ queryKey: analysisKey }, { cancelRefetch: false });
    }
    evidence.current = signature;
  }, [client, connection, signature, visible]);
}

export function useIdeasMarket(visible: boolean) {
  const { sidecar, status } = usePaperBrokerStatus();
  const connection: IdeasConnection = sidecar.status === "error" || status.isError || status.data?.adapter_state === "error" ? "unavailable"
    : sidecar.status === "starting" || status.isPending || status.data?.adapter_state === "connecting" ? "checking"
    : status.data?.connected ? "connected" : "disconnected";
  const enabled = visible && connection === "connected";
  useAutomaticPublishedLeadersRefresh(enabled);
  const assessment = useQuery({
    queryKey: marketKey, queryFn: ({ signal }) => parallaxApi.marketAssessment(signal), enabled,
    staleTime: 60_000, retry: false,
    refetchInterval: (query) => enabled ? refreshInterval(query.state.error ? undefined : query.state.data) : false,
  });
  useMarketReconciliation(connection, visible, assessment.data);
  const spy = useMarketIndex("SPY", "S&P 500", assessment.data, enabled);
  const qqq = useMarketIndex("QQQ", "Nasdaq 100", assessment.data, enabled);
  const iwm = useMarketIndex("IWM", "Russell 2000", assessment.data, enabled);
  const connectionId = status.data?.connected ? (status.data.connection_id ?? null) : null;
  return { connection, connectionId, sidecarStatus: sidecar.status, assessment, liveIndices: [spy, qqq, iwm] };
}

export type IdeasMarket = ReturnType<typeof useIdeasMarket>;
