import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { parallaxApi } from "@/modules/parallax/api";
import { errorText, ideasApi, valueText, type Candidate, type Comparison, type Period } from "./api";

function LinePlot({ series, label }: { series: { label: string; color: string; points: { date: string; value: number }[] }[]; label: string }) {
  const points = series.flatMap((s) => s.points);
  if (!points.length) return <p>{label} unavailable.</p>;
  const dates = [...new Set(points.map((p) => p.date))].sort();
  const low = Math.min(...points.map((p) => p.value));
  const high = Math.max(...points.map((p) => p.value));
  const x = (date: string) => 64 + dates.indexOf(date) / Math.max(1, dates.length - 1) * 680;
  const y = (value: number) => 200 - (value - low) / (high - low || 1) * 176;
  return <figure className="compare-plot"><figcaption>{label}</figcaption><div className="ideas-row">{series.map((s) => <span key={s.label} style={{ color: s.color }}>{s.label}</span>)}</div>
    <svg viewBox="0 0 800 240" role="img" aria-label={label}><title>{label}</title>
      {[low, (low + high) / 2, high].map((value, i) => <g key={i}><line x1="64" x2="744" y1={y(value)} y2={y(value)} stroke="var(--edge)" /><text x="54" y={y(value) + 4} textAnchor="end">{value.toFixed(2)}</text></g>)}
      {series.map((s) => <polyline key={s.label} fill="none" stroke={s.color} strokeWidth="2" points={s.points.map((p) => `${x(p.date)},${y(p.value)}`).join(" ")} />)}
      <text x="64" y="232">{dates[0]}</text><text x="744" y="232" textAnchor="end">{dates[dates.length - 1]}</text></svg></figure>;
}

export default function HistoricalCompare({ name }: { name: Candidate }) {
  const [period, setPeriod] = useState<Period>("3M");
  const [benchmark, setBenchmark] = useState("market");
  const [peerText, setPeerText] = useState("");
  const [peers, setPeers] = useState<{ conid: number; symbol: string }[]>([]);
  const resolve = useMutation({ mutationFn: async () => {
    const symbols = [...new Set(peerText.toUpperCase().split(/[\s,;]+/).filter(Boolean))];
    if (symbols.length > 3) throw new Error("Choose at most three peers.");
    return Promise.all(symbols.map(async (symbol) => { const result = await parallaxApi.resolveConid(symbol, "STK"); return { conid: result.conid, symbol: result.symbol }; }));
  }, onSuccess: (items) => { setPeers(items); setBenchmark("market"); } });
  const query = useQuery({ queryKey: ["ideas", "compare", name.conid, peers.map((p) => p.conid)], queryFn: () => ideasApi.compare(name.conid, peers.map((p) => p.conid)), retry: false });
  const data = query.data;
  const comparisons: { id: string; label: string; color: string; comparison: Comparison }[] = data ? [
    { id: "market", label: "SPY", color: "var(--ink2)", comparison: data.market },
    { id: "sector", label: data.sector_symbol ?? "Sector unavailable", color: "var(--warn)", comparison: data.sector },
    ...data.peers.map((item, i) => ({ id: String(item.conid), label: peers.find((p) => p.conid === item.conid)?.symbol ?? String(item.conid), color: ["#9B72CF", "#128D9D", "#BE6597"][i], comparison: item })),
  ] : [];
  const selected = comparisons.find((item) => item.id === benchmark);
  const result = selected?.comparison.periods?.[period];
  const available = result?.status === "available";
  const stockSeries = comparisons.find((item) => item.comparison.periods?.[period]?.status === "available")?.comparison.periods?.[period];
  const plot = [...(stockSeries ? [{ label: name.symbol, color: "var(--c30)", points: stockSeries.returns.map((p) => ({ date: p.date, value: p.stock })) }] : []),
    ...comparisons.filter((item) => item.comparison.periods?.[period]?.status === "available").map((item) => ({ label: item.label, color: item.color, points: item.comparison.periods![period]!.returns.map((p) => ({ date: p.date, value: p.benchmark })) }))];
  return <section><div className="ideas-row"><h2>{name.symbol} Compare</h2><label>Period<select aria-label="Compare period" value={period} onChange={(e) => setPeriod(e.target.value as Period)}>{["1M", "3M", "6M", "1Y"].map((p) => <option key={p}>{p}</option>)}</select></label>
    <label>RS benchmark<select aria-label="RS benchmark" value={benchmark} onChange={(e) => setBenchmark(e.target.value)}>{comparisons.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label></div>
    <form className="ideas-row peer-form" onSubmit={(e) => { e.preventDefault(); resolve.mutate(); }}><label>Peers (up to three tickers)<input aria-label="Compare peers" value={peerText} onChange={(e) => setPeerText(e.target.value)} placeholder="AMD, AVGO" /></label><Button type="submit" disabled={resolve.isPending}>Compare peers</Button></form>
    {resolve.error && <p role="alert">{errorText(resolve.error)}</p>}{query.error && <p role="alert">{errorText(query.error)}</p>}{query.isPending && <p role="status">Aligning completed TWS sessions…</p>}
    {data && <><div className="compare-verdict" role="status"><strong>{available ? `${result.verdict === "in_line" ? "In line with" : result.verdict === "leading" ? "Leading" : "Lagging"} ${selected?.label}` : "Comparison unavailable"}</strong>
      <p>{available ? `${result.point_difference >= 0 ? "+" : ""}${result.point_difference.toFixed(2)} pts over ${period}; ${result.from} to ${result.to}.` : result?.reason ?? selected?.comparison.reason ?? "Insufficient aligned history"}</p>
      <p>{selected?.comparison.flag === "rs_leads_price" ? "RS line at a new high before price: early strength." : selected?.comparison.flag === "aligned_highs" ? "RS and price at aligned highs." : selected?.comparison.flag === "none" ? "No early-strength flag." : "New-high comparison unavailable: needs 252 aligned sessions."}</p></div>
      <LinePlot label={`Returns from a common start (%) · ${period}`} series={plot} />
      {available && <LinePlot label={`${name.symbol} / ${selected?.label} relative-strength line`} series={[
        { label: "RS ratio", color: "var(--c30)", points: (selected?.comparison.rs_line ?? []).filter((p) => p.date >= result.from).map((p) => ({ date: p.date, value: p.ratio })) },
        { label: "50-session average", color: "var(--warn)", points: (selected?.comparison.rs_line ?? []).filter((p) => p.date >= result.from && p.sma_50 != null).map((p) => ({ date: p.date, value: p.sma_50! })) },
      ]} />}
      <div className="comparison-readings">{comparisons.map((item) => { const p = item.comparison.periods?.[period]; return <p key={item.id}>{name.symbol} vs {item.label}: {p?.status === "available" ? `${valueText(p.point_difference)} pts (${p.verdict.replace(/_/g, " ")})` : p?.reason ?? item.comparison.reason ?? "History unavailable"}</p>; })}</div>
      <p>Sector source: {data.sector_symbol ? `${data.sector_symbol} (${data.sector_source ?? "unavailable"})` : "Unavailable — no verified mapping"}. TWS completed sessions; prices aligned to the same start. Historical comparison, not a prediction.</p></>}
  </section>;
}
