import { lazy, Suspense, useCallback, useEffect, useId, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { create } from "zustand";
import { Button } from "@ui-sdk/react/button";
import { TickerSearch } from "../components/TickerSearch";
import { useAgentWorkspaceTicker } from "../agent/useAgentWorkspaceTicker";
import { Leaders } from "../ideas/Leaders";
import { useIdeasMarket, type IdeasMarket } from "../ideas/useIdeasMarket";
import { MarketStrip } from "../ideas/MarketStrip";
import { MarketDetailsPanel } from "../ideas/MarketDetailsPanel";
import { StockWatchlistControl } from "../ideas/StockWatchlistControl";
import { StockWorkspaceHeader, type StockView } from "../ideas/StockWorkspaceHeader";
import { Setups } from "../ideas/Setups";
import { LiveScanner } from "../ideas/LiveScanner";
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
const tabs = ["Setups", "Scanner", "Leaders", "Watchlists", "Alerts", "Thesis", "Playbooks"] as const;
type IdeasTab = typeof tabs[number];

function IdeasMarketLayout({ market, search, tab, setTab, children }: {
  market: IdeasMarket; search: ReactNode; tab: IdeasTab; setTab: (tab: IdeasTab) => void; children: ReactNode;
}) {
  const id = useId();
  const [detailsOpen, setDetailsOpen] = useState(false);
  const closeDetails = useCallback(() => setDetailsOpen(false), []);
  const assessment = market.assessment.data;
  return <>
    <header className="ideas-heading"><h1>Ideas</h1>{search}</header>
    <MarketStrip {...market} detailsOpen={detailsOpen} detailsId={id} onToggleDetails={() => setDetailsOpen(!detailsOpen)} />
    <nav className="ideas-tabs" aria-label="Ideas views">{tabs.map((name) =>
      <Button key={name} aria-current={tab === name ? "page" : undefined} onClick={() => setTab(name)}>{name}</Button>)}</nav>
    <div className="ideas-tab-body">
      {children}
      {detailsOpen && assessment && <MarketDetailsPanel id={id} market={assessment} onClose={closeDetails} />}
    </div>
  </>;
}

export default function Ideas() {
  const { notes, setNotes } = useNotes();
  const [searchParams] = useSearchParams();
  const [tab, setTab] = useState<IdeasTab>("Setups");
  const [selected, setSelected] = useState<Candidate | null>(null);
  useEffect(() => {
    const requested = searchParams.get("tab");
    if (requested && (tabs as readonly string[]).includes(requested)) {
      setTab(requested as IdeasTab);
      setSelected(null);
    }
  }, [searchParams]);
  useAgentWorkspaceTicker(selected?.symbol ?? null);
  const [mode, setMode] = useState<StockView>("chart");
  const market = useIdeasMarket(!selected);
  const pool = useQuery({ queryKey: ["ideas", "candidates"], queryFn: ideasApi.candidates, enabled: market.sidecarStatus === "ready", retry: false });
  const open = (name: Candidate, compare = false) => { setSelected(name); setMode(compare ? "compare" : "chart"); };
  const search = <TickerSearch label={selected ? "Change symbol" : "Search ticker"} candidates={pool.data?.items}
    onSelect={(stock) => selected ? setSelected(stock) : open(stock)} />;
  return <div className="workspace-content ideas-workspace">
    {selected ? <StockWorkspaceHeader stock={selected} view={mode} onView={setMode} onBack={() => setSelected(null)} search={search}
      watchlistAction={<StockWatchlistControl key={selected.conid} stock={pool.data?.items.find((item) => item.conid === selected.conid) ?? selected}
        lists={pool.data?.watchlists ?? []} />} /> : null}
    {selected ? <Suspense fallback={<p role="status">Loading {mode}…</p>}>{mode === "chart" ? <ChartPlanWorkspace key={selected.conid} instrument={selected} chart={(draftPanel, draftAction, planLevels) => <IdeasChart name={selected} draftPanel={draftPanel} draftAction={draftAction} planLevels={planLevels} />} /> : <Compare name={selected} candidates={pool.data?.items ?? []} onSelect={setSelected} />}</Suspense>
      : <IdeasMarketLayout market={market} search={search} tab={tab} setTab={setTab}>
      {(["Setups", "Leaders", "Watchlists"] as string[]).includes(tab) && !pool.data && <p role="status">{pool.error ? errorText(pool.error) : market.sidecarStatus === "error" ? "Orbit’s data service is unavailable." : "Loading candidate pool…"} {pool.error && <Button onClick={() => void pool.refetch()}>Retry candidate pool</Button>}</p>}
      {tab === "Setups" && pool.data && <Setups pool={pool.data} open={open} market={market} />}
      {tab === "Scanner" && <LiveScanner open={open} connected={market.connection === "connected"} />}
      {tab === "Leaders" && pool.data && <Leaders pool={pool.data} open={open} onOpenWatchlists={() => setTab("Watchlists")} brokerConnected={market.connection === "connected"} />}
      {tab === "Watchlists" && pool.data && <CandidateLists pool={pool.data} open={open} />}
      {tab === "Alerts" && <Alerts open={open} connection={market.connection} />}{tab === "Playbooks" && <Playbooks />}
      {tab === "Thesis" && <ThesisPanel notes={notes} onNotesChange={setNotes} />}</IdeasMarketLayout>}
  </div>;
}
