import { lazy, Suspense, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { create } from "zustand";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { parallaxApi } from "@/modules/parallax/api";
import { Leaders } from "../ideas/Leaders";
import { useIdeasMarket } from "../ideas/useIdeasMarket";
import { MarketStrip } from "../ideas/MarketStrip";
import { Setups } from "../ideas/Setups";
import { CandidateLists } from "../ideas/CandidateLists";
import { Alerts } from "../ideas/Alerts";
import { Playbooks } from "../ideas/Playbooks";
import { ThesisPanel } from "../agent/ThesisPanel";
import { errorText, ideasApi, type Candidate } from "../ideas/api";
import { ChartPlanWorkspace } from "../plans/ChartPlanWorkspace";
import "../ideas/ideas.css";

const IdeasChart = lazy(() => import("../ideas/IdeasChart"));
const Compare = lazy(() => import("../ideas/Compare"));
const useNotes = create<{ notes: string; setNotes: (notes: string) => void }>((set) => ({ notes: "", setNotes: (notes) => set({ notes }) }));
const tabs = ["Setups", "Leaders", "Watchlists", "Alerts", "Thesis", "Playbooks"] as const;

export default function Ideas() {
  const { notes, setNotes } = useNotes();
  const [tab, setTab] = useState<typeof tabs[number]>("Setups");
  const [selected, setSelected] = useState<Candidate | null>(null);
  const [mode, setMode] = useState("chart");
  const market = useIdeasMarket(!selected);
  const [symbol, setSymbol] = useState("");
  const [searchError, setSearchError] = useState("");
  const [searching, setSearching] = useState(false);
  const pool = useQuery({ queryKey: ["ideas", "candidates"], queryFn: ideasApi.candidates, retry: false });
  const open = (name: Candidate, compare = false) => { setSelected(name); setMode(compare ? "compare" : "chart"); };
  return <div className="workspace-content ideas-workspace">
    <div className="screen-heading"><h1>What’s your idea?</h1><p>Read the market, find a setup, and inspect the evidence.</p></div>
    {!selected && <MarketStrip {...market} />}
    <form className="ideas-row symbol-search" onSubmit={async (event) => {
      event.preventDefault(); setSearching(true); setSearchError("");
      try { const result = await parallaxApi.resolveConid(symbol.trim().toUpperCase(), "STK"); open({ ...result, name: result.companyName ?? null, lists: [], leader: false }); }
      catch (error) { setSearchError(errorText(error)); } finally { setSearching(false); }
    }}><label htmlFor="ideas-symbol">Inspect a stock</label><input id="ideas-symbol" aria-label="Stock ticker" placeholder="Ticker, e.g. NVDA" value={symbol} onChange={(e) => setSymbol(e.target.value)} required maxLength={30} />
      <Button type="submit" disabled={searching}>{searching ? "Finding stock…" : "Open chart"}</Button></form>
    {searchError && <p role="alert">{searchError}</p>}
    {selected ? <><div className="ideas-row ideas-tabs"><Button onClick={() => setSelected(null)}>Back to ideas</Button><strong>{selected.symbol}</strong>
      <Button aria-pressed={mode === "chart"} onClick={() => setMode("chart")}>Chart</Button><Button aria-pressed={mode === "compare"} onClick={() => setMode("compare")}>Compare</Button></div>
      <Suspense fallback={<p role="status">Loading {mode}…</p>}>{mode === "chart" ? <ChartPlanWorkspace key={selected.conid} instrument={selected} chart={(draftPanel) => <IdeasChart name={selected} draftPanel={draftPanel} />} /> : <Compare name={selected} candidates={pool.data?.items ?? []} onSelect={setSelected} />}</Suspense></>
      : <><nav className="ideas-tabs" aria-label="Ideas views">{tabs.map((name) => <Button key={name} aria-current={tab === name ? "page" : undefined} onClick={() => setTab(name)}>{name}</Button>)}</nav>
      {(["Setups", "Leaders", "Watchlists"] as string[]).includes(tab) && !pool.data && <p role="status">{pool.error ? errorText(pool.error) : "Loading candidate pool…"} {pool.error && <Button onClick={() => void pool.refetch()}>Retry candidate pool</Button>}</p>}
      {tab === "Setups" && pool.data && <Setups pool={pool.data} open={open} market={market} />}
      {tab === "Leaders" && pool.data && <Leaders pool={pool.data} open={open} onOpenWatchlists={() => setTab("Watchlists")} brokerConnected={market.connection === "connected"} />}
      {tab === "Watchlists" && pool.data && <CandidateLists pool={pool.data} open={open} />}
      {tab === "Alerts" && <Alerts open={open} />}{tab === "Playbooks" && <Playbooks />}
      {tab === "Thesis" && <section className="foundation-card thesis-card"><h2>Start from a thesis</h2>
        <label htmlFor="idea-notes">Idea notes</label>
        <Textarea id="idea-notes" aria-label="Idea notes" value={notes} onValueChange={setNotes}
          placeholder="What caught your attention? What would change your mind?" rows={6} />
        <p>Notes stay on this device while Orbit is open. Use the ticker and risk fields to turn the thesis into draft alternatives.</p>
        <ThesisPanel notes={notes} />
      </section>}</>}
  </div>;
}
