import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Button } from "@ui-sdk/react/button";
import { Textarea } from "@ui-sdk/react/textarea";
import { Pin, X } from "lucide-react";
import { AgentCoachingCard } from "./agent/AgentCoachingCard";
import { useAgentCoaching, type CoachingTrigger } from "./agent/useAgentCoaching";
import { useAgentRuntime } from "./agent/useAgentRuntime";
import { useAgentDockConversation } from "./agent/useAgentDockConversation";
import { useAgentPromptDraft, type AgentPromptRequest } from "./agent/useAgentPromptDraft";
import { providerDisplay } from "./agent/providerDisplay";
import type { RegisteredReview, ReviewFinding } from "@/types/agentReview";
import { AgentReviewCard } from "./agent/AgentReviewCard";
import { useAgentReview } from "./agent/useAgentReview";
import { reviewEvidenceElement } from "./agent/useAgentReviewWorkspace";
import "./agent/agent.css";

interface AgentDockProps {
  open: boolean;
  overlay: boolean;
  pinned: boolean;
  ticker: string | null;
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
      if (!panel.open) panel.showModal();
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
      sidebar.current?.querySelector<HTMLButtonElement>("[data-close-agent]")?.focus();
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

function DockPrivacy({ expanded, onToggle, provider, positions }: {
  expanded: boolean; onToggle: () => void; provider: string; positions: boolean;
}) {
  return <>
    <Button className="dock-privacy-toggle" type="button" aria-expanded={expanded} aria-controls="agent-privacy" onClick={onToggle}>Privacy</Button>
    <div id="agent-privacy" className="dock-privacy" hidden={!expanded}>
      <p>Provider · {provider}</p>
      <p>Positions {positions ? "sharing enabled" : "private"}. Messages and screenshots you send go to your selected provider.</p>
      <p>Order controls and credentials stay outside the agent’s context.</p>
    </div>
  </>;
}

function DockEmpty({ connected, pending, unavailable, onOpenSettings }: {
  connected: boolean; pending: boolean; unavailable: boolean; onOpenSettings?: () => void;
}) {
  if (unavailable) return <p className="dock-empty">Agent unavailable</p>;
  if (connected) return <p className="dock-empty">What are you looking at?</p>;
  if (pending) return <p className="dock-empty">Checking agent connection…</p>;
  return <p className="dock-empty">Connect a provider in <Link to="/settings" onClick={onOpenSettings}>Settings</Link> to chat.</p>;
}

function DockComposer({ ticker, connected, sending, message, setMessage, input, onSubmit }: {
  ticker: string | null; connected: boolean; sending: boolean;
  message: string; setMessage: (v: string) => void;
  input: React.RefObject<HTMLTextAreaElement | null>; onSubmit: () => void;
}) {
  return <form className="dock-composer" data-agent-hidden="" onSubmit={(event) => {
    event.preventDefault();
    if (event.nativeEvent.isTrusted && connected) onSubmit();
  }}>
    <label htmlFor="agent-message" className="sr-only">Message the agent</label>
    <Textarea ref={input} id="agent-message" value={message} onValueChange={setMessage} maxLength={4000}
      placeholder={ticker ? `Ask about ${ticker}…` : "Ask about a market idea…"} />
    <div className="dock-composer-actions">
      {ticker && <Button type="button" disabled={message.trimEnd().length + ticker.length + 1 > 4000}
        onClick={() => { setMessage(`${message.trimEnd()}${message.trim() ? " " : ""}${ticker}`); input.current?.focus(); }}>Insert {ticker}</Button>}
      <Button type="submit" disabled={!connected || sending || !message.trim()}>{sending ? "Sending…" : "Send"}</Button>
    </div>
  </form>;
}

export function AgentDock({ open, overlay, pinned, ticker, brokerScope, coachingRequest, promptRequest, onClose, onTogglePin, onRestoreFocus,
  reviewTarget, reviewRun, onClearReview }: AgentDockProps) {
  const { data, isPending, isError } = useAgentRuntime();
  const [privacy, setPrivacy] = useState(false);
  const { message, setMessage, thread, send, sending } = useAgentDockConversation();
  const coaching = useAgentCoaching(brokerScope, data?.settings.connection);
  const occupied = sending || coaching.pending;
  const review = useAgentReview(reviewTarget, brokerScope, isError ? undefined : data, occupied || !open);
  const reviewedSequence = useRef<number | undefined>(undefined);
  const returnEvidence = useRef<HTMLElement | null>(null);
  const restoreFocus = useCallback(() => {
    if (returnEvidence.current?.isConnected) {
      returnEvidence.current.focus();
      returnEvidence.current = null;
    } else onRestoreFocus();
  }, [onRestoreFocus]);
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
  const connected = data?.credential === "configured";
  const provider = connected ? providerDisplay[data.settings.connection.provider].name : "No provider connected";

  useEffect(() => {
    if (!coachingRequest || coachingRequest.id === lastHandledRef.current || review.pending || occupied) return;
    if (coachingRequest.trigger.kind === "debrief" && !brokerScope) return;
    lastHandledRef.current = coachingRequest.id;
    coaching.run(coachingRequest.trigger);
  }, [brokerScope, coachingRequest, coaching, occupied, review.pending]);
  useEffect(() => { if (open && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight; }, [open, overlay, thread, coaching.result, reviewTarget?.id, review.explanation]);

  return <DockFrame {...{ open, overlay, onClose }} onRestoreFocus={restoreFocus}>
    <DockHeading ticker={ticker} {...{ pinned, overlay, onClose, onTogglePin }} />
    <div className="dock-coaching-bar" data-agent-hidden="">
      <Button type="button" disabled={!brokerScope || occupied || !!review.pending} onClick={() => coaching.run({ kind: "debrief" })}>{coaching.pending ? "Checking…" : "EOD Debrief"}</Button>
    </div>
    <div className="dock-conversation" ref={scroll} role="log" aria-label="Conversation" data-agent-hidden="">
      <AgentCoachingCard result={coaching.result} pending={coaching.pending} error={coaching.error} onDismiss={coaching.clear} />
      {!thread.length && !coaching.result && !reviewTarget && <DockEmpty connected={connected} pending={isPending} unavailable={isError || data?.credential === "unavailable"} onOpenSettings={overlay ? onClose : undefined} />}
      <ol>{thread.map(({ id, question, reply }) => <li key={id}>
        <p className="dock-message dock-question"><span className="sr-only">You: </span>{question}</p>
        {reply ? <p className="dock-message agent-answer"><span className="sr-only">Orbit Agent: </span>{reply.content}</p> : <p className="dock-pending">Thinking…</p>}
      </li>)}</ol>
      {reviewTarget && <AgentReviewCard target={reviewTarget} review={review} connected={connected && !isError}
        provider={provider} occupied={occupied} onClear={() => { onClearReview(); input.current?.focus(); }} onFocus={focusEvidence} />}
    </div>
    <DockComposer {...{ ticker, message, setMessage, input }}
      sending={sending || review.pending === "explanation"}
      connected={(reviewTarget ? review.canExplain : connected) && !coaching.pending && !review.pending}
      onSubmit={() => {
        if (reviewTarget) {
          if (message.trim() && review.explain(message)) setMessage("");
        } else if (data) send(data.settings.connection);
      }} />
    <DockPrivacy expanded={privacy} onToggle={() => setPrivacy(!privacy)} provider={provider} positions={!!data?.settings.share_positions} />
  </DockFrame>;
}
