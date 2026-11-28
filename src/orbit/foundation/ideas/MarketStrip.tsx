import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi, type MarketInstrumentEvidence } from "@/modules/parallax/api";
import { analysisKey, errorText, valueText } from "./api";

export function MarketStrip() {
  const client = useQueryClient();
  const query = useQuery({ queryKey: ["ideas", "market"], queryFn: () => parallaxApi.marketAssessment(), staleTime: 60_000, retry: false });
  const market = query.data;
  const spyTrend = market?.indices.find(({ symbol }) => symbol === "SPY")?.trend;
  const participation = market?.participation;
  const stance = market?.posture;
  return <section className="foundation-card market-strip" aria-label="Market posture">
    <dl className="market-summary">
      <div><dt>Market stance</dt><dd className="market-stance" data-stance={stance}>{stance ?? (query.isPending ? "Checking…" : "Unavailable")}</dd></div>
      <div><dt>SPY trend</dt><dd>{spyTrend ?? "Unavailable"}</dd></div>
      <div><dt>Sectors above 50-day avg.</dt><dd>{participation?.available ? `${participation.confirmed_above} of ${participation.total} confirmed` : "Unavailable"}</dd>
        {!!participation?.missing && <span>{participation.available} of {participation.total} available</span>}</div>
    </dl>
    <div className="market-controls">
      {market?.evidence_session && <span>Completed session · {market.evidence_session}</span>}
      <Button onClick={async () => { await query.refetch(); await client.invalidateQueries({ queryKey: analysisKey }); }} disabled={query.isFetching}>{query.isFetching ? "Checking market…" : "Refresh market"}</Button>
    </div>
    {query.error && <p role="status">{errorText(query.error)} Connect the paper Gateway in Settings, then refresh the market.</p>}
    {market && <details><summary>How Orbit reads the market</summary>
      <ul>{[...market.indices, ...market.sectors].map((item) => <MarketInstrument key={item.symbol} item={item} />)}</ul>
      {market.issues.map((issue) => <p key={issue}>{issue}</p>)}
    </details>}
  </section>;
}

function MarketInstrument({ item }: { item: MarketInstrumentEvidence }) {
  return <li><strong>{item.symbol}</strong> · {item.unavailable_reason ?? `${item.trend ?? "Trend unavailable"} · Close ${valueText(item.close)} · 21-day EMA ${valueText(item.ema21)} · 50-day SMA ${valueText(item.sma50)}`}</li>;
}
