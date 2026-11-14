import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi } from "@/modules/parallax/api";
import { analysisKey, errorText, valueText } from "./api";

export function MarketStrip() {
  const client = useQueryClient();
  const query = useQuery({ queryKey: ["ideas", "market"], queryFn: () => parallaxApi.marketAssessment(), staleTime: 60_000, retry: false });
  const market = query.data;
  return <section className="foundation-card market-strip" aria-label="Market posture">
    <div className="ideas-row"><strong className="posture-badge">Market: {market?.posture ?? "unavailable"}</strong>
      <span>Completed-session evidence {market?.evidence_session ?? "unavailable"}</span>
      <Button onClick={async () => { await query.refetch(); await client.invalidateQueries({ queryKey: analysisKey }); }} disabled={query.isFetching}>{query.isFetching ? "Checking market…" : "Refresh market"}</Button></div>
    {query.error && <p role="status">{errorText(query.error)} Connect the paper Gateway in Settings, then refresh the market.</p>}
    {market && <><div className="market-indices">{market.indices.map((item) => <div key={item.symbol}><b>{item.symbol}</b>
      <output>{valueText(item.close)}</output><span>{item.trend ?? "Unavailable"}</span></div>)}</div>
      <p>Sectors: {market.participation.confirmed_above} confirmed above their 50-day average; {market.participation.available} of {market.participation.total} available.
        {market.participation.missing > 0 && ` ${market.participation.missing} unavailable — participation is incomplete.`}</p>
      <details><summary>Why this posture?</summary><ul>{[...market.indices, ...market.sectors].map((item) => <li key={item.symbol}>{item.symbol}: {item.unavailable_reason ?? `${item.trend ?? "Unavailable"}; close ${valueText(item.close)}, 21-day EMA ${valueText(item.ema21)}, 50-day SMA ${valueText(item.sma50)}`}</li>)}</ul>
        {market.issues.map((issue) => <p key={issue}>{issue}</p>)}</details></>}
  </section>;
}
