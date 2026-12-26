import { lazy, Suspense, useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useOutletContext, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { create } from "zustand";
import { Button } from "@ui-sdk/react/button";
import { agentApi } from "@/services/agentApi";
import type { SetupDraftResponse } from "@/types/agentThesis";
import type { ChartPlanDraft } from "@/types/chartPlanDraft";
import type { DiscoveryState } from "@/types/ideasDiscovery";
import { ThesisPanel } from "../agent/ThesisPanel";
import type { AgentShellOutletContext } from "../agent/useAgentCoaching";
import { useAgentWorkspaceTicker } from "../agent/useAgentWorkspaceTicker";
import { TickerSearch } from "../components/TickerSearch";
import { Alerts } from "../ideas/Alerts";
import { errorText, ideasApi, type Candidate, type PlaybookId } from "../ideas/api";
import { CandidateLists } from "../ideas/CandidateLists";
import { DiscoveryControls } from "../ideas/components/DiscoveryControls";
import { challengeAvailability } from "../ideas/domain/setupChallenge";
import { Leaders } from "../ideas/Leaders";
import { LiveScanner } from "../ideas/LiveScanner";
import { MarketDetailsPanel } from "../ideas/MarketDetailsPanel";
import { MarketStrip } from "../ideas/MarketStrip";
import { Playbooks } from "../ideas/Playbooks";
import { Setups } from "../ideas/Setups";
import { StockWatchlistControl } from "../ideas/StockWatchlistControl";
import { StockWorkspaceHeader, type StockView } from "../ideas/StockWorkspaceHeader";
import { useIdeasDiscovery } from "../ideas/useIdeasDiscovery";
import { useIdeasMarket, type IdeasMarket } from "../ideas/useIdeasMarket";
import { setupReviewSelection } from "../ideas/useSetupComparison";
import { FirstRunExplore, FirstRunInvite, GettingStarted } from "../onboarding/GettingStarted";
import { useGettingStarted } from "../onboarding/useGettingStarted";
import { ChartPlanWorkspace } from "../plans/ChartPlanWorkspace";
import "../ideas/ideas.css";

const IdeasChart = lazy(() => import("../ideas/IdeasChart"));
const Compare = lazy(() => import("../ideas/Compare"));
const useNotes = create<{ notes: string; setNotes: (notes: string) => void }>((set) => ({ notes: "", setNotes: (notes) => set({ notes }) }));
const tabs = ["Setups", "Scanner", "Leaders", "Watchlists", "Alerts", "Thesis", "Playbooks"] as const;
type IdeasTab = typeof tabs[number];

function toChartPlanDraft(response: SetupDraftResponse): ChartPlanDraft {
  const { draft, symbol, conid } = response;
  return {
    id: `setup-draft-${conid}-${Date.now()}`,
    revision: 0,
    reason: null,
    fields: {
      symbol,
      conid,
      entry: draft.entry !== null ? String(draft.entry) : "",
      stop: draft.stop !== null ? String(draft.stop) : "",
      trigger: draft.trigger !== null ? String(draft.trigger) : "",
      riskBudget: String(draft.risk_budget),
      targets: draft.targets.map(String),
      horizon: draft.horizon,
      playbook: draft.playbook,
      watching: true,
      entryExpiresAt: null,
    },
  };
}

function IdeasMarketLayout({ market, discovery, search, tab, setTab, children }: {
  market: IdeasMarket; discovery: DiscoveryState; search: ReactNode; tab: IdeasTab; setTab: (tab: IdeasTab) => void; children: ReactNode;
}) {
  const id = useId();
  const [detailsOpen, setDetailsOpen] = useState(false);
  const closeDetails = useCallback(() => setDetailsOpen(false), []);
  const assessment = market.assessment.data;
  const showMarket = tab === "Setups" || tab === "Scanner";
  const showFeed = showMarket && (market.connection === "connected" || market.connection === "disconnected");
  useEffect(() => { if (!showMarket) closeDetails(); }, [showMarket, closeDetails]);
  return <>
    <header className="ideas-heading"><h1>Ideas</h1>{search}{showFeed && <DiscoveryControls discovery={discovery} variant="header" />}</header>
    {showMarket && <div className="ideas-market-context">
      {showFeed && <DiscoveryControls discovery={discovery} variant="banner" />}
      <MarketStrip {...market} sectorSummary={discovery.sectorSummary} detailsOpen={detailsOpen} detailsId={id} onToggleDetails={() => setDetailsOpen(!detailsOpen)} />
    </div>}
    <nav className="ideas-tabs" aria-label="Ideas views">{tabs.map((name) =>
      <Button key={name} aria-current={tab === name ? "page" : undefined} onClick={() => setTab(name)}>{name}</Button>)}</nav>
    <div className="ideas-tab-body">
      {children}
      {showMarket && detailsOpen && assessment && <MarketDetailsPanel id={id} market={assessment} onClose={closeDetails} />}
    </div>
  </>;
}

function useIdeasSelection() {
  const { notes, setNotes } = useNotes();
  const [searchParams] = useSearchParams();
  const [tab, setTab] = useState<IdeasTab>("Setups");
  const [selected, setSelected] = useState<Candidate | null>(null);
  const [seededDraft, setSeededDraft] = useState<ChartPlanDraft | undefined>(undefined);
  useEffect(() => {
    const requested = searchParams.get("tab");
    if (requested && (tabs as readonly string[]).includes(requested)) {
      setTab(requested as IdeasTab);
      setSelected(null);
      setSeededDraft(undefined);
    }
  }, [searchParams]);
  const [inspectedSymbol, setInspectedSymbol] = useState<string | null>(null);
  useAgentWorkspaceTicker(selected?.symbol ?? (tab === "Setups" ? inspectedSymbol : null));
  const [mode, setMode] = useState<StockView>("chart");
  const [watchlistConid, setWatchlistConid] = useState<number | null>(null);
  const open = (name: Candidate, compare = false, watchlist = false) => {
    setWatchlistConid(watchlist ? name.conid : null);
    setSeededDraft(undefined);
    setSelected(name);
    setMode(compare ? "compare" : "chart");
  };
  const draftFromSetup = (stock: Candidate, playbookId?: PlaybookId | null) => {
    setWatchlistConid(null);
    setSelected(stock);
    setMode("chart");
    void agentApi.proposeSetupDraft({ conid: stock.conid, playbook_id: playbookId })
      .then((res) => { if (res.conid === stock.conid) setSeededDraft(toChartPlanDraft(res)); })
      .catch(() => { setSeededDraft(undefined); });
  };
  return {
    notes, setNotes, tab, setTab, selected, setSelected, mode, setMode, open,
    draftFromSetup, seededDraft, clearSeededDraft: () => setSeededDraft(undefined),
    setInspectedSymbol, watchlistConid, setWatchlistConid,
  };
}

export default function Ideas() {
  const guide = useGettingStarted();
  const state = useIdeasSelection();
  const market = useIdeasMarket(!state.selected && !guide.requested);
  const pool = useQuery({ queryKey: ["ideas", "candidates"], queryFn: ideasApi.candidates,
    enabled: !guide.requested && market.sidecarStatus === "ready", retry: false });
  const discovery = useIdeasDiscovery({
    visible: !guide.requested,
    chartOpen: !!state.selected,
    scannerOpen: state.tab === "Scanner",
    market,
    pool: pool.data,
  });
  if (guide.requested) return <div className="workspace-content"><GettingStarted guide={guide} /></div>;
  return <IdeasWorkspace {...{ guide, state, market, pool, discovery }} />;
}

type IdeasWorkspaceProps = {
  guide: ReturnType<typeof useGettingStarted>;
  state: ReturnType<typeof useIdeasSelection>;
  market: IdeasMarket;
  pool: ReturnType<typeof useQuery<Awaited<ReturnType<typeof ideasApi.candidates>>>>;
  discovery: DiscoveryState;
};

function IdeasWorkspace({ guide, state, market, pool, discovery }: IdeasWorkspaceProps) {
  const { tab, setTab, selected, setSelected, open, draftFromSetup } = state;
  const results = useRef<HTMLDivElement>(null);
  const challengeCap = useMemo(
    () => guide.runtime.isError ? null : challengeAvailability(guide.runtime.data),
    [guide.runtime.data, guide.runtime.isError],
  );
  const { openAgentPrompt } = useOutletContext<AgentShellOutletContext | undefined>() ?? {};
  const openThesisInDock = openAgentPrompt
    ? (notes: string, sym?: string) => openAgentPrompt(
        `Build a trade plan from my thesis: ${notes}`,
        { replace: true, ...(sym ? { ticker: sym } : {}) },
      )
    : undefined;
  const search = <TickerSearch label={selected ? "Change symbol" : "Search ticker"} candidates={pool.data?.items}
    onSelect={(stock) => { guide.closeDraft(); state.clearSeededDraft(); if (selected) { state.setWatchlistConid(null); setSelected(stock); } else open(stock); }} />;
  function scan() {
    setTab("Setups");
    requestAnimationFrame(() => results.current?.focus());
  }
  return <div className="workspace-content ideas-workspace">
    {!selected && guide.invite && <FirstRunInvite begin={guide.begin} dismiss={guide.dismiss} />}
    {!selected && guide.exploring && <FirstRunExplore guide={guide} scan={scan} />}
    {selected ? <SelectedIdeasWorkspace {...{ guide, state, candidates: pool.data, search, discovery, stock: selected }} />
      : <IdeasMarketLayout market={market} discovery={discovery} search={search} tab={tab} setTab={setTab}><div ref={results} tabIndex={-1}>
        {(["Leaders", "Watchlists"] as string[]).includes(tab) && !pool.data && <p role="status">
          {pool.error ? errorText(pool.error) : market.sidecarStatus === "error" ? "Orbit’s data service is unavailable." : "Loading candidate pool…"}
          {pool.error && <Button onClick={() => void pool.refetch()}>Retry candidate pool</Button>}
        </p>}
        {tab === "Setups" && <Setups discovery={discovery} open={open}
          openWatchlists={!pool.isError && pool.data?.watchlists.length ? stock => open(stock, false, true) : undefined}
          onDraftSetupPlan={draftFromSetup}
          onAskAboutSetup={guide.askAboutSetup} onInspectSymbol={state.setInspectedSymbol}
          challengeAvailability={challengeCap} />}
        {tab === "Scanner" && <LiveScanner discovery={discovery} open={open} />}
        {tab === "Leaders" && pool.data && <Leaders pool={pool.data} open={open} onOpenWatchlists={() => setTab("Watchlists")} brokerConnected={market.connection === "connected"} />}
        {tab === "Watchlists" && pool.data && <CandidateLists pool={pool.data} open={open} />}
        {tab === "Alerts" && <Alerts open={open} connection={market.connection} />}{tab === "Playbooks" && <Playbooks />}
        {tab === "Thesis" && <ThesisPanel notes={state.notes} onNotesChange={state.setNotes} onBuildInDock={openThesisInDock} />}
      </div></IdeasMarketLayout>}
  </div>;
}

function SelectedIdeasWorkspace({ guide, state, candidates, search, discovery, stock }: {
  guide: IdeasWorkspaceProps["guide"]; state: IdeasWorkspaceProps["state"];
  candidates: IdeasWorkspaceProps["pool"]["data"]; search: ReactNode; stock: Candidate; discovery: DiscoveryState;
}) {
  const { mode, setMode, setSelected, seededDraft, clearSeededDraft } = state;
  const setupRow = discovery.allRows.find((row) => row.candidate.conid === stock.conid);
  const setupContext = setupRow ? setupReviewSelection(discovery, setupRow) : undefined;
  const activeDraft = seededDraft?.fields.conid === stock.conid ? seededDraft : undefined;
  return <>
    <StockWorkspaceHeader stock={stock} view={mode} onView={setMode} search={search}
      onBack={() => { setSelected(null); clearSeededDraft(); guide.closeDraft(); }}
      watchlistAction={<StockWatchlistControl key={stock.conid} initiallyOpen={state.watchlistConid === stock.conid} stock={candidates?.items.find((item) => item.conid === stock.conid) ?? stock}
        lists={candidates?.watchlists ?? []} />} />
    {guide.exploring && <section className="first-run-actions first-run-chart" aria-label="Paper plan guide">
      <Button onClick={() => guide.askAboutSetup(stock)}>Ask the Agent about {stock.symbol}</Button>
      {guide.paper ? <Button className="first-run-primary" onClick={() => { setMode("chart"); guide.prepare(stock); }}>Prepare a paper draft</Button>
        : <Link className="first-run-action" to="/settings#paper-broker">Connect IBKR Paper</Link>}
    </section>}
    <Suspense fallback={<p role="status">Loading {mode}…</p>}>{mode === "chart" ?
      <ChartPlanWorkspace key={`${stock.conid}:${activeDraft?.id ?? "manual"}`} instrument={stock}
        initialDraft={activeDraft} paperOnly={guide.exploring}
        startOpen={guide.paperDraft === stock.conid || Boolean(activeDraft)}
        onClose={() => { clearSeededDraft(); guide.closeDraft(); }}
        onSaved={guide.exploring ? guide.review : undefined}
        chart={(draftPanel, draftAction, planLevels) => <IdeasChart name={stock} setupContext={setupContext} draftPanel={draftPanel} draftAction={draftAction} planLevels={planLevels} />} />
      : <Compare name={stock} candidates={candidates?.items ?? []} onSelect={(next) => { clearSeededDraft(); guide.closeDraft(); setSelected(next); }} />}
    </Suspense>
  </>;
}
