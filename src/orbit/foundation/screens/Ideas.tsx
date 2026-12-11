import { lazy, Suspense, useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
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
import { FirstRunExplore, FirstRunInvite, GettingStarted } from "../onboarding/GettingStarted";
import { useGettingStarted } from "../onboarding/useGettingStarted";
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

function useIdeasSelection() {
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
  const [inspectedSymbol, setInspectedSymbol] = useState<string | null>(null);
  useAgentWorkspaceTicker(selected?.symbol ?? (tab === "Setups" ? inspectedSymbol : null));
  const [mode, setMode] = useState<StockView>("chart");
  const open = (name: Candidate, compare = false) => { setSelected(name); setMode(compare ? "compare" : "chart"); };
  return { notes, setNotes, tab, setTab, selected, setSelected, mode, setMode, open, setInspectedSymbol };
}

export default function Ideas() {
  const guide = useGettingStarted();
  const state = useIdeasSelection();
  const market = useIdeasMarket(!state.selected && !guide.requested);
  const pool = useQuery({ queryKey: ["ideas", "candidates"], queryFn: ideasApi.candidates,
    enabled: !guide.requested && market.sidecarStatus === "ready", retry: false });
  if (guide.requested) return <div className="workspace-content"><GettingStarted guide={guide} /></div>;
  return <IdeasWorkspace {...{ guide, state, market, pool }} />;
}

type IdeasWorkspaceProps = {
  guide: ReturnType<typeof useGettingStarted>;
  state: ReturnType<typeof useIdeasSelection>;
  market: IdeasMarket;
  pool: ReturnType<typeof useQuery<Awaited<ReturnType<typeof ideasApi.candidates>>>>;
};

function IdeasWorkspace({ guide, state, market, pool }: IdeasWorkspaceProps) {
  const { tab, setTab, selected, setSelected, open } = state;
  const results = useRef<HTMLDivElement>(null);
  const search = <TickerSearch label={selected ? "Change symbol" : "Search ticker"} candidates={pool.data?.items}
    onSelect={(stock) => { guide.closeDraft(); if (selected) setSelected(stock); else open(stock); }} />;
  function scan() {
    setTab("Setups");
    requestAnimationFrame(() => results.current?.focus());
  }
  return <div className="workspace-content ideas-workspace">
    {!selected && guide.invite && <FirstRunInvite begin={guide.begin} dismiss={guide.dismiss} />}
    {!selected && guide.exploring && <FirstRunExplore guide={guide} scan={scan} />}
    {selected ? <SelectedIdeasWorkspace {...{ guide, state, candidates: pool.data, search, stock: selected }} />
      : <IdeasMarketLayout market={market} search={search} tab={tab} setTab={setTab}><div ref={results} tabIndex={-1}>
      {(["Setups", "Leaders", "Watchlists"] as string[]).includes(tab) && !pool.data && <p role="status">
        {pool.error ? errorText(pool.error) : market.sidecarStatus === "error" ? "Orbit’s data service is unavailable." : "Loading candidate pool…"}
        {pool.error && <Button onClick={() => void pool.refetch()}>Retry candidate pool</Button>}
      </p>}
      {tab === "Setups" && pool.data && <Setups pool={pool.data} open={open} market={market}
        onAskAboutSetup={guide.askAboutSetup} onInspectSymbol={state.setInspectedSymbol} />}
      {tab === "Scanner" && <LiveScanner open={open} connected={market.connection === "connected"} />}
      {tab === "Leaders" && pool.data && <Leaders pool={pool.data} open={open} onOpenWatchlists={() => setTab("Watchlists")} brokerConnected={market.connection === "connected"} />}
      {tab === "Watchlists" && pool.data && <CandidateLists pool={pool.data} open={open} />}
      {tab === "Alerts" && <Alerts open={open} connection={market.connection} />}{tab === "Playbooks" && <Playbooks />}
      {tab === "Thesis" && <ThesisPanel notes={state.notes} onNotesChange={state.setNotes} />}
    </div></IdeasMarketLayout>}
  </div>;
}

function SelectedIdeasWorkspace({ guide, state, candidates, search, stock }: {
  guide: IdeasWorkspaceProps["guide"]; state: IdeasWorkspaceProps["state"];
  candidates: IdeasWorkspaceProps["pool"]["data"]; search: ReactNode; stock: Candidate;
}) {
  const { mode, setMode, setSelected } = state;
  return <>
    <StockWorkspaceHeader stock={stock} view={mode} onView={setMode} search={search}
      onBack={() => { setSelected(null); guide.closeDraft(); }}
      watchlistAction={<StockWatchlistControl key={stock.conid} stock={candidates?.items.find((item) => item.conid === stock.conid) ?? stock}
        lists={candidates?.watchlists ?? []} />} />
    {guide.exploring && <section className="first-run-actions first-run-chart" aria-label="Paper plan guide">
      <Button onClick={() => guide.askAboutSetup(stock)}>Ask the Agent about {stock.symbol}</Button>
      {guide.paper ? <Button className="first-run-primary" onClick={() => { setMode("chart"); guide.prepare(stock); }}>Prepare a paper draft</Button>
        : <Link className="first-run-action" to="/settings#paper-broker">Connect IBKR Paper</Link>}
    </section>}
    <Suspense fallback={<p role="status">Loading {mode}…</p>}>{mode === "chart" ?
      <ChartPlanWorkspace key={stock.conid} instrument={stock} paperOnly={guide.exploring}
        startOpen={guide.paperDraft === stock.conid} onClose={guide.closeDraft} onSaved={guide.exploring ? guide.review : undefined}
        chart={(draftPanel, draftAction, planLevels) => <IdeasChart name={stock} draftPanel={draftPanel} draftAction={draftAction} planLevels={planLevels} />} />
      : <Compare name={stock} candidates={candidates?.items ?? []} onSelect={(next) => { guide.closeDraft(); setSelected(next); }} />}
    </Suspense>
  </>;
}
