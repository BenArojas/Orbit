import type { NativeControl } from "@/types/agentControls";
import { useCallback, useEffect, useLayoutEffect, useRef, type KeyboardEvent, type ReactNode } from "react";
import { AgentContextLine } from "./agent/components/AgentContextLine";
import { AgentStart } from "./agent/components/AgentStart";
import { useAgentContext } from "./agent/useAgentContext";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { Pin, X } from "lucide-react";
import { AgentCoachingCard } from "./agent/AgentCoachingCard";
import { useAgentCoaching, type CoachingTrigger } from "./agent/useAgentCoaching";
import { useAgentRuntime } from "./agent/useAgentRuntime";
import { useAgentDockConversation } from "./agent/useAgentDockConversation";
import { useAgentPromptDraft, type AgentPromptRequest } from "./agent/useAgentPromptDraft";
import { providerDisplay } from "./agent/providerDisplay";
import { actionFocus } from "./agent/domain/actionFocus";
import type { WorkspaceAction } from "@/types/agentActions";
import type { RegisteredReview, ReviewFinding } from "@/types/agentReview";
import { AgentReviewCard } from "./agent/AgentReviewCard";
import { AgentAnswer } from "./agent/components/AgentAnswer";
import { useAgentReview } from "./agent/useAgentReview";
import { reviewEvidenceElement } from "./agent/useAgentReviewWorkspace";
import "./agent/agent.css";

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
}

function useOverlayDialog(open: boolean, overlay: boolean, restoreFocus: () => void) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const panel = dialog.current;
    if (!overlay || !panel) return;
    if (open) {
      if (!panel.open) {
        panel.showModal();
        panel.querySelector<HTMLTextAreaElement>("#agent-message")?.focus();
      }
      return;
    }
    if (!panel.open) return;
    const finish = () => { panel.close(); restoreFocus(); };
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { finish(); return; }
    const timer = window.setTimeout(finish, 220);
    const finishOnTransition = (event: TransitionEvent) => {
      if (event.target === panel && event.propertyName === "transform") {
        window.clearTimeout(timer);
        finish();
      }
    };
    panel.addEventListener("transitionend", finishOnTransition);
    return () => { window.clearTimeout(timer); panel.removeEventListener("transitionend", finishOnTransition); };
  }, [open, overlay, restoreFocus]);
  return dialog;
}

function DockFrame({ open, overlay, onClose, onRestoreFocus, children }: Pick<AgentDockProps,
  "open" | "overlay" | "onClose" | "onRestoreFocus"> & { children: ReactNode }) {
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
    onCancel={(event) => { event.preventDefault(); onClose(); }}
    onClick={(event) => { if (event.target === event.currentTarget && open) onClose(); }}>
    <div className="agent-dock" inert={!open}>{children}</div>
  </dialog> : <div className="agent-dock-slot" data-open={open} inert={!open} aria-hidden={!open}>
    <aside id="orbit-agent-panel" ref={sidebar} className="agent-dock" aria-label="Orbit Agent" onKeyDown={handleEscape}>
      {children}
    </aside>
  </div>;
}

function DockHeading({ ticker, pinned, overlay, onClose, onTogglePin }: Pick<AgentDockProps, "ticker" | "pinned" | "overlay" | "onClose" | "onTogglePin">) {
  return <header className="dock-heading">
    <div><h2><i aria-hidden="true" />Orbit Agent</h2>{ticker && <span className="dock-context">Viewing {ticker}</span>}</div>
    <div className="dock-actions">
      {!overlay && <Button type="button" aria-label="Pin Orbit Agent" title={pinned ? "Unpin Orbit Agent" : "Pin Orbit Agent"}
        aria-pressed={pinned} onClick={onTogglePin}><Pin aria-hidden="true" size={16} /></Button>}
      <Button type="button" aria-label="Close Orbit Agent" title="Close Orbit Agent" data-close-agent="" onClick={onClose}><X aria-hidden="true" size={17} /></Button>
    </div>
  </header>;
}

function DockComposer({ placeholder, connected, sending, message, setMessage, input, onSubmit }: {
  placeholder: string; connected: boolean; sending: boolean;
  message: string; setMessage: (v: string) => void;
  input: React.RefObject<HTMLTextAreaElement | null>; onSubmit: () => void;
}) {
  return <form className="dock-composer" data-agent-hidden="" onSubmit={(event) => {
    event.preventDefault();
    if (event.nativeEvent.isTrusted && connected) onSubmit();
  }}>
    <label htmlFor="agent-message" className="sr-only">Message the agent</label>
    <Textarea ref={input} id="agent-message" value={message} onValueChange={setMessage} maxLength={4000}
      rows={2} placeholder={placeholder} onKeyDown={(event) => {
        if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing || !event.isTrusted) return;
        event.preventDefault();
        if (connected && !sending && message.trim()) event.currentTarget.form?.requestSubmit();
      }} />
    <div className="dock-composer-actions">
      <span>Shift + Enter for a new line</span>
      <Button type="submit" disabled={!connected || sending || !message.trim()}>{sending ? "Sending…" : "Send"}</Button>
    </div>
  </form>;
}

export function AgentDock({ open, overlay, pinned, ticker, brokerScope, coachingRequest, promptRequest, onClose, onTogglePin, onRestoreFocus,
  visibleControls = [], reviewTarget, reviewRun, onClearReview }: AgentDockProps) {
  const { data, isPending, isError } = useAgentRuntime();
  const scope = JSON.stringify([brokerScope, data?.settings, data?.credential]);
  const { message, setMessage, thread, messages, clear, send, sending } = useAgentDockConversation(scope, ticker);
  const coaching = useAgentCoaching(brokerScope, data?.settings.connection);
  const occupied = sending || coaching.pending;
  const review = useAgentReview(reviewTarget, brokerScope, isError ? undefined : data, occupied || !open, open);
  const context = useAgentContext(reviewTarget, review.current, ticker, isError ? undefined : data, reviewTarget ? review.dialogue.messages : messages, visibleControls);
  const symbol = context.workspace?.symbol;
  const placeholder = reviewTarget ? "Ask about this review…" : symbol ? `Ask about ${symbol}…` : "Ask a question…";
  const reviewedSequence = useRef<number | undefined>(undefined);
  const returnEvidence = useRef<HTMLElement | null>(null);
  const destination = useRef<(() => HTMLElement | null | undefined) | null>(null);
  const restoreFocus = useCallback(() => {
    const next = destination.current?.();
    destination.current = null;
    if (next?.isConnected) { next.focus(); return; }
    if (returnEvidence.current?.isConnected) {
      returnEvidence.current.focus();
      returnEvidence.current = null;
    } else onRestoreFocus();
  }, [onRestoreFocus]);
  function openedWorkspace(action: WorkspaceAction) {
    if (!reviewTarget) return;
    const find = () => actionFocus(action, reviewTarget.id);
    if (overlay) {
      destination.current = find;
      onClose();
    } else if (action === "showRules") {
      requestAnimationFrame(() => find()?.focus());
    }
  }
  function focusEvidence(finding: ReviewFinding) {
    if (!reviewTarget) return;
    const field = reviewEvidenceElement(reviewTarget.id, finding.field, finding.node_id);
    if (!field) return;
    const details = field.closest("details");
    if (details) details.open = true;
    if (overlay) {
      returnEvidence.current = field;
      onClose();
    } else field.focus();
  }
  useEffect(() => {
    if (!open || occupied || reviewRun === undefined || reviewRun === reviewedSequence.current) return;
    if (review.run()) reviewedSequence.current = reviewRun;
  }, [open, occupied, reviewRun, review.run]);
  const lastHandledRef = useRef<number | null>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  useAgentPromptDraft(open, promptRequest, setMessage, input);
  const connected = !isError && data?.credential === "configured";
  const provider = connected ? providerDisplay[data.settings.connection.provider].name : "No provider connected";

  useEffect(() => {
    if (!coachingRequest || coachingRequest.id === lastHandledRef.current || review.pending || occupied) return;
    if (coachingRequest.trigger.kind === "debrief" && !brokerScope) return;
    lastHandledRef.current = coachingRequest.id;
    coaching.run(coachingRequest.trigger);
  }, [brokerScope, coachingRequest, coaching, occupied, review.pending]);
  useEffect(() => { if (open && scroll.current) scroll.current.scrollTop = reviewTarget && !review.explanation && !thread.length ? 0 : scroll.current.scrollHeight; }, [open, overlay, thread, coaching.result, reviewTarget?.id, review.explanation]);

  const starters = !message.trim() && !occupied && !coaching.result && (reviewTarget
        ? !!review.current?.review_id && !review.pending && !review.explanation
        : !thread.length) && <AgentStart symbol={symbol} target={reviewTarget} connected={connected} pending={isPending}
          unavailable={isError || data?.credential === "unavailable"} onOpenSettings={overlay ? onClose : undefined}
          onChoose={(question) => { setMessage(question); input.current?.focus(); }} />;

  return <DockFrame {...{ open, overlay, onClose }} onRestoreFocus={restoreFocus}>
    <DockHeading ticker={ticker} {...{ pinned, overlay, onClose, onTogglePin }} />
    <div className="dock-conversation" ref={scroll} role="log" aria-label="Conversation" data-agent-hidden="">
      <AgentCoachingCard result={coaching.result} pending={coaching.pending} error={coaching.error} onDismiss={coaching.clear} />
      <ol>{thread.map(({ id, question, reply }) => <li key={id}>
        <p className="dock-message dock-question"><span className="sr-only">You: </span>{question}</p>
        {reply ? <AgentAnswer content={reply.content} /> : <p className="dock-pending">Thinking…</p>}
      </li>)}</ol>
      {reviewTarget && <AgentReviewCard target={reviewTarget} review={review} connected={connected && !isError}
        provider={provider} occupied={occupied} onClear={() => { context.excludeTicker(); onClearReview(); input.current?.focus(); }} onFocus={focusEvidence}
        onOpen={openedWorkspace} starters={starters} includeHistory={context.includeHistory} controls={context.controls} />}
      {!reviewTarget && starters}
    </div>
    <AgentContextLine context={context} onClear={reviewTarget ? (review.explanation && !review.pending ? review.dialogue.clear : undefined) : (thread.length && !sending ? clear : undefined)} />
    <DockComposer {...{ placeholder, message, setMessage, input }}
      sending={sending || review.pending === "explanation"}
      connected={(reviewTarget ? review.canExplain : connected) && !coaching.pending && !review.pending}
      onSubmit={() => {
        if (reviewTarget) {
          if (message.trim() && review.explain(message, context.includeHistory, context.controls)) setMessage("");
        } else if (data) send(data.settings.connection, context.workspace, context.includeHistory, context.controls);
      }} />
    <div className="dock-coaching-bar" data-agent-hidden="">
      <span>{provider}</span>
      <Button type="button" disabled={!brokerScope || occupied || !!review.pending} onClick={() => coaching.run({ kind: "debrief" })}>{coaching.pending ? "Checking…" : "EOD Debrief"}</Button>
    </div>
  </DockFrame>;
}
