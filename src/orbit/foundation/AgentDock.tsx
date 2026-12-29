import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { Pin, X } from "lucide-react";
import type { WorkspaceAction } from "@/types/agentActions";
import type { NativeControl } from "@/types/agentControls";
import type { AgentDockTab } from "@/types/agentDock";
import type { AgentStreamProgress, HitlResolutionInput, RagCitationTarget } from "@/types/agentInlineCards";
import type { RegisteredReview, ReviewFinding } from "@/types/agentReview";
import type { DockExchange } from "@/types/orbitChat";
import { AgentCoachingCard } from "./agent/AgentCoachingCard";
import { AgentReviewCard } from "./agent/AgentReviewCard";
import { AgentAnswer } from "./agent/components/AgentAnswer";
import { AgentBentoGrid } from "./agent/components/AgentBentoGrid";
import { AgentComposerPod } from "./agent/components/AgentComposerPod";
import { AgentDockResizeHandle } from "./agent/components/AgentDockResizeHandle";
import { AgentDockTabs } from "./agent/components/AgentDockTabs";
import { AgentInlineCardList } from "./agent/components/AgentInlineCardList";
import { AgentProgressPill } from "./agent/components/AgentProgressPill";
import { AgentStart } from "./agent/components/AgentStart";
import { actionFocus } from "./agent/domain/actionFocus";
import { buildReviewBentoTiles, resolveAutoDockTab } from "./agent/domain/dockBentoMetrics";
import { providerDisplay } from "./agent/providerDisplay";
import { useAgentCoaching, type CoachingTrigger } from "./agent/useAgentCoaching";
import { useAgentContext } from "./agent/useAgentContext";
import { useAgentDockConversation } from "./agent/useAgentDockConversation";
import { useAgentDockResize } from "./agent/useAgentDockResize";
import { useAgentPromptDraft, type AgentPromptRequest } from "./agent/useAgentPromptDraft";
import { useAgentReview } from "./agent/useAgentReview";
import { reviewEvidenceElement } from "./agent/useAgentReviewWorkspace";
import { useAgentRuntime } from "./agent/useAgentRuntime";
import "./agent/agentTypeScale.css";
import "./agent/agent.css";
import "./agent/agentDockSheet.css";

interface AgentDockProps {
  open: boolean;
  overlay: boolean;
  pinned: boolean;
  ticker: string | null;
  visibleControls?: NativeControl[];
  reviewTarget?: RegisteredReview;
  reviewRun?: number;
  onClearReview: () => void;
  brokerScope?: string;
  coachingRequest?: { id: number; trigger: CoachingTrigger } | null;
  promptRequest?: AgentPromptRequest | null;
  onClose: () => void;
  onTogglePin: () => void;
  onRestoreFocus: () => void;
  onOpenCitation?: (target: RagCitationTarget) => void;
}

function useOverlayDialog(open: boolean, overlay: boolean, restoreFocus: () => void) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const panel = dialog.current;
    if (!overlay || !panel) return;
    if (open) {
      if (!panel.open) { panel.showModal(); panel.querySelector<HTMLTextAreaElement>("#agent-message")?.focus(); }
      return;
    }
    if (!panel.open) return;
    const finish = () => { panel.close(); restoreFocus(); };
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { finish(); return; }
    const timer = window.setTimeout(finish, 220);
    const onEnd = (e: TransitionEvent) => { if (e.target === panel && e.propertyName === "transform") { window.clearTimeout(timer); finish(); } };
    panel.addEventListener("transitionend", onEnd);
    return () => { window.clearTimeout(timer); panel.removeEventListener("transitionend", onEnd); };
  }, [open, overlay, restoreFocus]);
  return dialog;
}

function DockFrame({ open, overlay, onClose, onRestoreFocus, resizeHandle, children }: Pick<AgentDockProps,
  "open" | "overlay" | "onClose" | "onRestoreFocus"> & { resizeHandle?: ReactNode; children: ReactNode }) {
  const dialog = useOverlayDialog(open, overlay, onRestoreFocus);
  const sidebar = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (!open || overlay) return;
    const active = document.activeElement;
    if (active instanceof HTMLElement && active.getAttribute("aria-controls") === "orbit-agent-panel") {
      sidebar.current?.querySelector<HTMLTextAreaElement>("#agent-message")?.focus();
    }
  }, [open, overlay]);

  function handleEscape(event: KeyboardEvent) {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    event.stopPropagation();
    onClose();
  }

  return overlay ? <dialog id="orbit-agent-panel" ref={dialog} className="agent-overlay" aria-label="Orbit Agent" data-open={open}
    onCancel={(e) => { e.preventDefault(); onClose(); }} onClick={(e) => { if (e.target === e.currentTarget && open) onClose(); }}>
    <div className="agent-dock" inert={!open}>{children}</div>
  </dialog> : <div className="agent-dock-slot" data-open={open} inert={!open} aria-hidden={!open}>
    {resizeHandle}
    <aside id="orbit-agent-panel" ref={sidebar} className="agent-dock" aria-label="Orbit Agent" onKeyDown={handleEscape}>
      {children}
    </aside>
  </div>;
}

function DockHeading({ ticker, pinned, overlay, onClose, onTogglePin }: Pick<AgentDockProps, "ticker" | "pinned" | "overlay" | "onClose" | "onTogglePin">) {
  return <header className="dock-heading">
    <div className="dock-heading-title">
      <h2><i aria-hidden="true" />Orbit Agent</h2>
      {ticker && <span className="dock-context">Viewing {ticker}</span>}
    </div>
    <div className="dock-actions">
      {!overlay && <Button type="button" aria-label="Pin Orbit Agent" title={pinned ? "Unpin Orbit Agent" : "Pin Orbit Agent"}
        aria-pressed={pinned} onClick={onTogglePin}><Pin aria-hidden="true" size={16} /></Button>}
      <Button type="button" aria-label="Close Orbit Agent" title="Close Orbit Agent" data-close-agent="" onClick={onClose}><X aria-hidden="true" size={17} /></Button>
    </div>
  </header>;
}

function CompactReviewBanner({ target, review, onInspectRules, onClear }: {
  target: RegisteredReview; review: ReturnType<typeof useAgentReview>; onInspectRules: () => void; onClear: () => void;
}) {
  return <section className="dock-compact-review" aria-label="Active review context">
    <div className="dock-compact-review-head">
      <strong>{target.label}</strong>
      <div className="dock-compact-review-actions">
        <Button type="button" onClick={onInspectRules}>Inspect rules</Button>
        <Button type="button" onClick={onClear}>Clear context</Button>
      </div>
    </div>
    <AgentBentoGrid tiles={buildReviewBentoTiles(target, review.current).slice(0, 2)} ariaLabel="Active review summary" />
  </section>;
}

function CopilotThreadItem({ item, showProgress, progress, onDraftPrompt, onResolveHitl, onOpenCitation }: {
  item: DockExchange; showProgress: boolean; progress: AgentStreamProgress | null;
  onDraftPrompt: (prompt: string) => void; onResolveHitl: (input: HitlResolutionInput) => void;
  onOpenCitation?: (target: RagCitationTarget) => void;
}) {
  const answerText = item.reply?.content ?? item.streamingText;
  const cards = item.cards ?? [];
  const showPending = !answerText && !item.reply && cards.length === 0 && !showProgress;
  return <li>
    <p className="dock-message dock-question"><span className="sr-only">You: </span>{item.question}</p>
    {cards.length > 0 && <AgentInlineCardList cards={cards} onDraftPrompt={onDraftPrompt} onResolveHitl={onResolveHitl} onOpenCitation={onOpenCitation} />}
    {showProgress && progress && <AgentProgressPill progress={progress} />}
    {answerText ? <AgentAnswer content={answerText} /> : (showPending ? <p className="dock-pending">Thinking…</p> : null)}
  </li>;
}

function CopilotTabPanel({ reviewTarget, review, thread, progress, progressTargetCardId, sending, starters, onInspectRules, onClear, onDraftPrompt, onResolveHitl, onOpenCitation }: {
  reviewTarget?: RegisteredReview; review: ReturnType<typeof useAgentReview>;
  thread: readonly DockExchange[]; progress: AgentStreamProgress | null; progressTargetCardId: string | null;
  sending: boolean; starters: ReactNode; onInspectRules: () => void; onClear: () => void;
  onDraftPrompt: (prompt: string) => void; onResolveHitl: (input: HitlResolutionInput) => void;
  onOpenCitation?: (target: RagCitationTarget) => void;
}) {
  const reviewExchanges = reviewTarget ? review.dialogue.exchanges : [];
  return <div className="dock-tabpanel-stack" role="log" aria-label="Conversation">
    {reviewTarget && <CompactReviewBanner target={reviewTarget} review={review} onInspectRules={onInspectRules} onClear={onClear} />}
    {thread.length > 0 && <ol className="dock-thread-list" aria-busy={sending}>{thread.map((item, idx) => {
      const hasTarget = progressTargetCardId ? (item.cards ?? []).some((c) => c.id === progressTargetCardId) : idx === thread.length - 1;
      return <CopilotThreadItem key={item.id} item={item} showProgress={Boolean(progress) && hasTarget} progress={progress}
        onDraftPrompt={onDraftPrompt} onResolveHitl={onResolveHitl} onOpenCitation={onOpenCitation} />;
    })}</ol>}
    {reviewExchanges.length > 0 && <ol className="dock-thread-list agent-review-exchanges">{reviewExchanges.map(({ id, question, reply }) => <li key={id}>
      <p className="dock-message dock-question"><span className="sr-only">You: </span>{question}</p>
      {reply ? <AgentAnswer coaching content={reply.content} /> : <p className="dock-pending">Thinking…</p>}
    </li>)}</ol>}
    {starters}
  </div>;
}

function AuditEmptyState() {
  return <section className="dock-tab-empty" aria-label="Rule Audit">
    <h3>Rule Audit</h3>
    <p>Select a setup, chart, plan, or scenario in the workspace and run Review to inspect rule checks and evidence here.</p>
  </section>;
}

function DockFooterBar({ provider, occupied, reviewPending, brokerScope, coachingPending, onMorningBrief, onDebrief }: {
  provider: string; occupied: boolean; reviewPending: boolean; brokerScope?: string;
  coachingPending: boolean; onMorningBrief: () => void; onDebrief: () => void;
}) {
  return <div className="dock-coaching-bar" data-agent-hidden="">
    <span className="dock-provider-status">{provider}</span>
    <div className="dock-coaching-actions">
      <Button type="button" disabled={occupied || reviewPending} onClick={onMorningBrief}>Morning Brief</Button>
      <Button type="button" disabled={!brokerScope || occupied || reviewPending} onClick={onDebrief}>
        {coachingPending ? "Checking…" : "EOD Debrief"}
      </Button>
    </div>
  </div>;
}

function useDockFocusNavigation(overlay: boolean, reviewTarget: RegisteredReview | undefined, onClose: () => void, onRestoreFocus: () => void) {
  const returnEvidence = useRef<HTMLElement | null>(null);
  const destination = useRef<(() => HTMLElement | null | undefined) | null>(null);
  const restoreFocus = useCallback(() => {
    const next = destination.current?.();
    destination.current = null;
    if (next?.isConnected) { next.focus(); return; }
    if (returnEvidence.current?.isConnected) { returnEvidence.current.focus(); returnEvidence.current = null; }
    else onRestoreFocus();
  }, [onRestoreFocus]);
  const openedWorkspace = useCallback((action: WorkspaceAction) => {
    if (!reviewTarget) return;
    const find = () => actionFocus(action, reviewTarget.id);
    if (overlay) { destination.current = find; onClose(); }
    else if (action === "showRules") requestAnimationFrame(() => find()?.focus());
  }, [onClose, overlay, reviewTarget]);
  const focusEvidence = useCallback((finding: ReviewFinding) => {
    if (!reviewTarget) return;
    const field = reviewEvidenceElement(reviewTarget.id, finding.field, finding.node_id);
    if (!field) return;
    const details = field.closest("details");
    if (details) details.open = true;
    if (overlay) { returnEvidence.current = field; onClose(); } else field.focus();
  }, [onClose, overlay, reviewTarget]);
  return { restoreFocus, openedWorkspace, focusEvidence };
}

function useDockAutoEffects(opts: {
  open: boolean; occupied: boolean; reviewRun?: number; review: ReturnType<typeof useAgentReview>;
  coachingRequest?: { id: number; trigger: CoachingTrigger } | null; brokerScope?: string;
  coaching: ReturnType<typeof useAgentCoaching>; promptRequest?: AgentPromptRequest | null;
  setActiveTab: (tab: AgentDockTab) => void; activeTab: AgentDockTab;
  scroll: React.RefObject<HTMLDivElement | null>; nearBottom: React.RefObject<boolean>;
  threadLen: number; contentVersion: string; targetId?: string;
}) {
  const reviewedSeq = useRef<number | undefined>(undefined);
  const lastCoachId = useRef<number | null>(null);
  const lastPromptId = useRef<number | null>(null);
  const prevThreadLen = useRef(0);
  const { open, occupied, reviewRun, review, coachingRequest, brokerScope, coaching, promptRequest, setActiveTab, activeTab, scroll, nearBottom, threadLen, contentVersion, targetId } = opts;
  useEffect(() => {
    if (!open || occupied || reviewRun === undefined || reviewRun === reviewedSeq.current) return;
    if (review.run()) { reviewedSeq.current = reviewRun; setActiveTab(resolveAutoDockTab({ type: "review_requested" })); }
  }, [open, occupied, reviewRun, review, setActiveTab]);
  useEffect(() => {
    if (!coachingRequest || coachingRequest.id === lastCoachId.current || review.pending || occupied) return;
    const needsBroker = coachingRequest.trigger.kind === "debrief" || (coachingRequest.trigger.kind === "brief" && coachingRequest.trigger.phase === "close");
    if (needsBroker && !brokerScope) return;
    lastCoachId.current = coachingRequest.id;
    setActiveTab(resolveAutoDockTab({ type: "coaching_requested" }));
    coaching.run(coachingRequest.trigger);
  }, [brokerScope, coachingRequest, coaching, occupied, review.pending, setActiveTab]);
  useEffect(() => {
    if (!promptRequest || promptRequest.id === lastPromptId.current) return;
    lastPromptId.current = promptRequest.id;
    setActiveTab(resolveAutoDockTab({ type: "prompt_drafted" }));
  }, [promptRequest, setActiveTab]);
  useEffect(() => {
    const newTurn = threadLen > prevThreadLen.current;
    prevThreadLen.current = threadLen;
    if (!open || !scroll.current) return;
    if (activeTab === "audit") { scroll.current.scrollTop = 0; return; }
    if (newTurn || nearBottom.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [open, activeTab, scroll, nearBottom, threadLen, contentVersion, coaching.result, targetId, review.explanation]);
}

function DockBody(props: {
  activeTab: AgentDockTab; setActiveTab: (t: AgentDockTab) => void;
  reviewTarget?: RegisteredReview; review: ReturnType<typeof useAgentReview>;
  thread: readonly DockExchange[]; progress: AgentStreamProgress | null; progressTargetCardId: string | null;
  sending: boolean; starters: ReactNode; connected: boolean; provider: string;
  occupied: boolean; brokerScope?: string; coaching: ReturnType<typeof useAgentCoaching>;
  includeHistory: boolean; controls?: ReturnType<typeof useAgentContext>["controls"];
  onClear: () => void; onDraftPrompt: (prompt: string) => void; onResolveHitl: (input: HitlResolutionInput) => void;
  onOpenCitation?: (target: RagCitationTarget) => void;
  onFocus: (f: ReviewFinding) => void; onOpen: (a: WorkspaceAction) => void;
  onMorningBrief: () => void; onDebrief: () => void;
  scroll: React.RefObject<HTMLDivElement | null>; onScroll: () => void;
}) {
  const { activeTab, setActiveTab, reviewTarget, review, thread, progress, progressTargetCardId, sending, starters, connected, provider, occupied, brokerScope, coaching } = props;
  return <div id={`agent-panel-${activeTab}`} className="dock-conversation" ref={props.scroll} onScroll={props.onScroll}
    role="tabpanel" aria-labelledby={`agent-tab-${activeTab}`} data-agent-hidden="">
    {activeTab === "copilot" && <CopilotTabPanel reviewTarget={reviewTarget} review={review} thread={thread} progress={progress}
      progressTargetCardId={progressTargetCardId} sending={sending}
      starters={starters} onInspectRules={() => setActiveTab("audit")} onClear={props.onClear}
      onDraftPrompt={props.onDraftPrompt} onResolveHitl={props.onResolveHitl} onOpenCitation={props.onOpenCitation} />}
    {activeTab === "audit" && (reviewTarget
      ? <AgentReviewCard target={reviewTarget} review={review} connected={connected} provider={provider} occupied={occupied}
          onClear={props.onClear} onFocus={props.onFocus} onOpen={props.onOpen} starters={starters}
          includeHistory={props.includeHistory} controls={props.controls} />
      : <AuditEmptyState />)}
    {activeTab === "brief" && <AgentCoachingCard result={coaching.result} pending={coaching.pending} error={coaching.error}
      onDismiss={coaching.clear} showEmptyState actionsDisabled={occupied || !!review.pending}
      debriefDisabled={!brokerScope || occupied || !!review.pending}
      onRunMorningBrief={props.onMorningBrief} onRunDebrief={props.onDebrief} />}
  </div>;
}

function renderDockStarters(opts: {
  message: string; occupied: boolean; reviewTarget?: RegisteredReview; review: ReturnType<typeof useAgentReview>;
  threadLen: number; symbol?: string; connected: boolean; isPending: boolean; unavailable: boolean;
  overlay: boolean; onClose: () => void; setMessage: (v: string) => void; input: React.RefObject<HTMLTextAreaElement | null>;
}) {
  const { message, occupied, reviewTarget, review, threadLen, symbol, connected, isPending, unavailable, overlay, onClose, setMessage, input } = opts;
  const show = !message.trim() && !occupied && (!reviewTarget ? !threadLen : !review.pending && !review.explanation && !threadLen);
  if (!show) return null;
  return <AgentStart symbol={symbol} target={review.canExplain ? reviewTarget : undefined} connected={connected}
    pending={isPending} unavailable={unavailable} onOpenSettings={overlay ? onClose : undefined}
    onChoose={(q) => { setMessage(q); input.current?.focus(); }} />;
}

export function AgentDock(props: AgentDockProps) {
  const { open, overlay, pinned, ticker, brokerScope, coachingRequest, promptRequest, onClose, onTogglePin, onRestoreFocus, visibleControls = [], reviewTarget, reviewRun, onClearReview } = props;
  const queryClient = useQueryClient();
  const onHitlConfirmed = useCallback((kind: "hitl_alert" | "hitl_draft") => {
    void queryClient.invalidateQueries({ queryKey: kind === "hitl_draft" ? ["plans"] : ["triggers"] });
  }, [queryClient]);
  const { data, isPending, isError } = useAgentRuntime();
  const scope = JSON.stringify([brokerScope, data?.settings, data?.credential]);
  const { message, setMessage, thread, messages, progress, progressTargetCardId, contentVersion, clear, send, resolveHitl, sending } = useAgentDockConversation(scope, ticker, onHitlConfirmed);
  const coaching = useAgentCoaching(brokerScope, data?.settings.connection);
  const occupied = sending || coaching.pending;
  const review = useAgentReview(reviewTarget, brokerScope, isError ? undefined : data, occupied || !open, open);
  const context = useAgentContext(reviewTarget, review.current, ticker, isError ? undefined : data, reviewTarget ? review.dialogue.messages : messages, visibleControls);
  const resize = useAgentDockResize(overlay);
  const [activeTab, setActiveTab] = useState<AgentDockTab>("copilot");
  const nav = useDockFocusNavigation(overlay, reviewTarget, onClose, onRestoreFocus);
  const scroll = useRef<HTMLDivElement>(null);
  const nearBottom = useRef(true);
  const input = useRef<HTMLTextAreaElement>(null);
  const onConversationScroll = () => {
    const el = scroll.current;
    if (el) nearBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 64;
  };
  useAgentPromptDraft(open, promptRequest, setMessage, input);
  useDockAutoEffects({ open, occupied, reviewRun, review, coachingRequest, brokerScope, coaching, promptRequest, setActiveTab, activeTab, scroll, nearBottom, threadLen: thread.length, contentVersion, targetId: reviewTarget?.id });
  const connected = !isError && data?.credential === "configured";
  const provider = connected ? providerDisplay[data.settings.connection.provider].name : "No provider connected";
  const symbol = context.workspace?.symbol ?? context.fallbackWorkspace?.symbol;
  const placeholder = reviewTarget && review.canExplain ? "Ask about this review…" : symbol ? `Ask about ${symbol}…` : "Ask a question…";
  const starters = renderDockStarters({ message, occupied, reviewTarget, review, threadLen: thread.length, symbol, connected, isPending, unavailable: isError || data?.credential === "unavailable", overlay, onClose, setMessage, input });
  const draftPrompt = (prompt: string) => { setMessage(prompt); input.current?.focus(); };
  const clearCtx = () => { context.excludeTicker(); onClearReview(); input.current?.focus(); };
  const runMorning = () => { setActiveTab("brief"); coaching.run({ kind: "brief", phase: "pre_market" }); };
  const runEod = () => { setActiveTab("brief"); coaching.run({ kind: "debrief" }); };
  const submit = () => {
    if (!message.trim() || !data) return;
    if (reviewTarget && review.canExplain) { if (review.explain(message, context.includeHistory, context.controls)) setMessage(""); return; }
    if (activeTab === "brief") setActiveTab("copilot");
    send(data.settings.connection, reviewTarget ? context.fallbackWorkspace : context.workspace, reviewTarget ? false : context.includeHistory, reviewTarget ? undefined : context.controls);
  };
  const clearChat = reviewTarget && review.explanation && !review.pending ? review.dialogue.clear : (thread.length && !sending ? clear : undefined);
  return <DockFrame open={open} overlay={overlay} onClose={onClose} onRestoreFocus={nav.restoreFocus} resizeHandle={!overlay ? <AgentDockResizeHandle resize={resize} /> : undefined}>
    <DockHeading ticker={ticker} pinned={pinned} overlay={overlay} onClose={onClose} onTogglePin={onTogglePin} />
    <AgentDockTabs activeTab={activeTab} onSelectTab={setActiveTab} auditCount={review.current?.findings.length ?? 0} />
    <DockBody activeTab={activeTab} setActiveTab={setActiveTab} reviewTarget={reviewTarget} review={review} thread={thread} progress={progress} progressTargetCardId={progressTargetCardId} sending={sending} starters={starters} connected={connected} provider={provider} occupied={occupied} brokerScope={brokerScope} coaching={coaching} includeHistory={context.includeHistory} controls={context.controls} onClear={clearCtx} onDraftPrompt={draftPrompt} onResolveHitl={resolveHitl} onOpenCitation={props.onOpenCitation} onFocus={nav.focusEvidence} onOpen={nav.openedWorkspace} onMorningBrief={runMorning} onDebrief={runEod} scroll={scroll} onScroll={onConversationScroll} />
    <AgentComposerPod context={context} onClearChat={clearChat} placeholder={placeholder} message={message} setMessage={setMessage} input={input} sending={sending || review.pending === "explanation"} connected={connected && !coaching.pending && review.pending !== "explanation"} onSubmit={submit} />
    <DockFooterBar provider={provider} occupied={occupied} reviewPending={!!review.pending} brokerScope={brokerScope} coachingPending={coaching.pending} onMorningBrief={runMorning} onDebrief={runEod} />
  </DockFrame>;
}
