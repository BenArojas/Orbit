import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi } from "@/modules/parallax/api";
import { Picker } from "../components/Picker";
import { errorText, ideasApi, valueText, type Candidate, type Comparison, type Period } from "./api";
import { CompareCanvasPlot } from "./CompareCanvasPlot";

const PERIOD_ITEMS = (["1M", "3M", "6M", "1Y"] as const).map((p) => ({ value: p, label: p }));

export default function HistoricalCompare({ name, onSectorChange }: { name: Candidate; onSectorChange?: (symbol: string | null) => void }) {
  const [period, setPeriod] = useState<Period>("3M");
  const [benchmark, setBenchmark] = useState("market");
  const [peerText, setPeerText] = useState("");
  const [peers, setPeers] = useState<{ conid: number; symbol: string }[]>([]);
  const resolve = useMutation({ mutationFn: async () => {
    const symbols = [...new Set(peerText.toUpperCase().split(/[\s,;]+/).filter(Boolean))];
    if (symbols.length > 3) throw new Error("Choose at most three peers.");
    return Promise.all(symbols.map(async (symbol) => {
      const result = await parallaxApi.resolveConid(symbol, "STK");
      return { conid: result.conid, symbol: result.symbol };
    }));
  }, onSuccess: (items) => { setPeers(items); setBenchmark("market"); } });
  const query = useQuery({
    queryKey: ["ideas", "compare", name.conid, peers.map((p) => p.conid)],
    queryFn: () => ideasApi.compare(name.conid, peers.map((p) => p.conid)),
    retry: false,
  });
  const data = query.data;
  useEffect(() => { onSectorChange?.(data?.sector_symbol ?? null); }, [data?.sector_symbol, onSectorChange]);
  const comparisons: { id: string; label: string; color: string; comparison: Comparison }[] = data ? [
    { id: "market", label: "SPY", color: "var(--ink2)", comparison: data.market },
    { id: "sector", label: data.sector_symbol ?? "Sector unavailable", color: "var(--warn)", comparison: data.sector },
    ...data.peers.map((item, i) => ({
      id: String(item.conid),
      label: peers.find((p) => p.conid === item.conid)?.symbol ?? String(item.conid),
      color: ["#9B72CF", "#128D9D", "#BE6597"][i],
      comparison: item,
    })),
  ] : [];
  const selected = comparisons.find((item) => item.id === benchmark);
  const result = selected?.comparison.periods?.[period];
  const available = result?.status === "available";
  const stockSeries = comparisons.find((item) => item.comparison.periods?.[period]?.status === "available")?.comparison.periods?.[period];
  const returnsPlot = [
    ...(stockSeries ? [{ label: name.symbol, color: "var(--c30)", points: stockSeries.returns.map((p) => ({ date: p.date, value: p.stock })) }] : []),
    ...comparisons.filter((item) => item.comparison.periods?.[period]?.status === "available")
      .map((item) => ({ label: item.label, color: item.color, points: item.comparison.periods![period]!.returns.map((p) => ({ date: p.date, value: p.benchmark })) })),
  ];
  const rsPlot = available ? [
    { label: "RS ratio", color: "var(--c30)", points: (selected?.comparison.rs_line ?? []).filter((p) => p.date >= result.from).map((p) => ({ date: p.date, value: p.ratio })) },
    { label: "50-session avg", color: "var(--warn)", points: (selected?.comparison.rs_line ?? []).filter((p) => p.date >= result.from && p.sma_50 != null).map((p) => ({ date: p.date, value: p.sma_50! })) },
  ] : [];

  return <section className="strength-results historical-compare">
    <div className="compare-bar">
      <div className="compare-pickers">
        <Picker label="Period" accessibleLabel="Compare period" value={period}
          groups={[{ items: PERIOD_ITEMS }]} onChange={(value) => setPeriod(value as Period)} />
        <Picker label="RS benchmark" accessibleLabel="RS benchmark" value={benchmark}
          groups={[{ items: comparisons.length ? comparisons.map((c) => ({ value: c.id, label: c.label })) : [{ value: "market", label: "SPY" }] }]}
          onChange={setBenchmark} />
      </div>
      <form className="peer-inline-form" onSubmit={(e) => { e.preventDefault(); resolve.mutate(); }}>
        <input aria-label="Compare peers" value={peerText} onChange={(e) => setPeerText(e.target.value)} placeholder="Peers: AMD, AVGO" />
        <Button type="submit" disabled={resolve.isPending}>Compare peers</Button>
      </form>
    </div>
    {resolve.error && <p role="alert">{errorText(resolve.error)}</p>}
    {query.error && <p role="alert">{errorText(query.error)}</p>}
    {query.isPending && <p role="status">Aligning completed TWS sessions…</p>}
    {data && <>
      <div className="compare-verdict" role="status">
        <div>
          <strong data-verdict={available ? result.verdict : undefined}>{available ? `${result.verdict === "in_line" ? "In line with" : result.verdict === "leading" ? "Leading" : "Lagging"} ${selected?.label}` : "Comparison unavailable"}</strong>
          <p>{available ? `${result.point_difference >= 0 ? "+" : ""}${result.point_difference.toFixed(2)} pts over ${period} (${result.from} to ${result.to})` : result?.reason ?? selected?.comparison.reason ?? "Insufficient aligned history"}</p>
        </div>
        <span className="compare-flag">{selected?.comparison.flag === "rs_leads_price" ? "RS new high before price · early strength" : selected?.comparison.flag === "aligned_highs" ? "RS and price at aligned highs" : selected?.comparison.flag === "none" ? "No early-strength flag" : "Needs 252 aligned sessions for new-high check"}</span>
      </div>
      <CompareCanvasPlot title={`Returns from a common start (%) · ${period}`} series={returnsPlot} height={240} unit="%" zeroLine />
      {available && <CompareCanvasPlot title={`${name.symbol} / ${selected?.label} relative-strength line`} series={rsPlot} height={175} unit="ratio" />}
      <div className="comparison-readings">
        {comparisons.map((item) => {
          const p = item.comparison.periods?.[period];
          return <span key={item.id} className="comparison-pill">
            <strong>{name.symbol} vs {item.label}:</strong>{" "}
            {p?.status === "available" ? `${valueText(p.point_difference)} pts (${p.verdict.replace(/_/g, " ")})` : p?.reason ?? item.comparison.reason ?? "Unavailable"}
          </span>;
        })}
      </div>
      <p className="compare-footnote">Sector source: {data.sector_symbol ? `${data.sector_symbol} (${data.sector_source ?? "unavailable"})` : "Unavailable — no verified mapping"}. TWS completed sessions aligned to a common start; historical data only.</p>
    </>}
  </section>;
}
