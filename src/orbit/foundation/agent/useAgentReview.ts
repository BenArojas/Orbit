import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { agentApi } from "@/services/agentApi";
import type { AgentStatus } from "@/types/agent";
import type { AgentControl } from "@/types/agentControls";
import type { RegisteredReview, ReviewSnapshot } from "@/types/agentReview";
import { isLocalDraftReview } from "./domain/reviewSubject";
import { useReviewDialogue } from "./useReviewDialogue";

interface StoredReview { key: string; label: string; snapshot: ReviewSnapshot }
interface RequestState {
  key: string;
  mode: "local" | "explanation";
  background?: boolean;
  controller: AbortController;
}

const STRUCTURAL_GRACE_MS = 85_000;

function localSnapshot(target: RegisteredReview, status: ReviewSnapshot["status"]): ReviewSnapshot {
  return {
    status, label: target.label, findings: "findings" in target ? target.findings : [],
    observed_at: target.observedAt ?? null, valid_until: null, review_id: null,
  };
}

function useReviewKey(target: RegisteredReview | undefined, broker: string | undefined, runtime: AgentStatus | undefined) {
  const scope = target && JSON.stringify([target.id, target.identity, broker, runtime?.settings, runtime?.credential]);
  const [identity, setIdentity] = useState({ scope, generation: 0 });
  if (identity.scope !== scope) setIdentity({ scope, generation: identity.generation + 1 });
  return scope ? `${identity.generation}:${scope}` : undefined;
}

function useReviewExpiry(key: string | undefined, deadline: number, occupied: boolean, expire: () => void) {
  const [expired, setExpired] = useState<string>();
  const reload = useRef<string | undefined>(undefined);
  const token = Number.isFinite(deadline) ? `${key}:${deadline}` : undefined;
  const stale = !!token && (expired === token || deadline <= Date.now());
  useEffect(() => {
    if (!token || stale) return;
    let timer: number | undefined;
    function schedule() {
      const delay = deadline - Date.now();
      if (delay <= 0) setExpired(token);
      else timer = window.setTimeout(schedule, Math.min(delay, 2_147_483_647));
    }
    schedule();
    return () => window.clearTimeout(timer);
  }, [deadline, stale, token]);
  useEffect(() => {
    if (!stale || occupied || reload.current === token) return;
    reload.current = token;
    expire();
  }, [expire, occupied, stale, token]);
  return stale;
}

function canExplainSnapshot(
  target: RegisteredReview | undefined,
  visible: ReviewSnapshot | undefined,
  runtime: AgentStatus | undefined,
  stale: boolean,
  open: boolean,
  deadline: number,
) {
  const isSetup = Boolean(target && "selection" in target && (target.selection.kind === "setup" || target.selection.kind === "chart"));
  const withinGrace = !stale || (Boolean(open && isSetup) && Number.isFinite(deadline) && Date.now() - deadline < STRUCTURAL_GRACE_MS);
  return withinGrace && visible?.status === "ready" && !!visible.review_id && runtime?.credential === "configured";
}

export function useAgentReview(
  target: RegisteredReview | undefined, broker: string | undefined,
  runtime: AgentStatus | undefined, occupied: boolean, open = false,
) {
  const key = useReviewKey(target, broker, runtime);
  const localOnly = isLocalDraftReview(target);
  const ref = useRef<RequestState | null>(null);
  const refreshOnExpiry = useRef(false);
  const [stored, setStored] = useState<StoredReview>();
  const [pending, setPending] = useState<RequestState | null>(null);
  useLayoutEffect(() => () => { ref.current?.controller.abort(); ref.current = null; refreshOnExpiry.current = false; }, [key]);
  const matched = localOnly && target ? localSnapshot(target, "ready") : (key && stored?.key === key ? stored.snapshot : undefined);
  const dialogue = useReviewDialogue(key);
  const deadline = matched?.valid_until ? Date.parse(matched.valid_until) : NaN;
  const shared = { key, ref, setPending, occupied };
  const load = (clearDialogue: boolean, autoRearm: boolean) =>
    loadLocal(target, shared, setStored, clearDialogue ? dialogue.clear : undefined, autoRearm, refreshOnExpiry);
  const run = () => { const req = load(true, false); if (req) refreshOnExpiry.current = true; return req; };
  const stale = useReviewExpiry(key, deadline, occupied, () => {
    if (ref.current?.mode === "local") { ref.current.controller.abort(); ref.current = null; setPending(null); }
    if (refreshOnExpiry.current && ref.current?.mode !== "explanation") { refreshOnExpiry.current = false; void load(false, open); }
  });
  useLocalReview(!localOnly && open && !occupied && !matched && !stale && pending?.key !== key ? key : undefined, run);
  const keepStale = Boolean(open && matched?.status === "ready");
  const visible = stale && !keepStale ? undefined : matched;
  const canExplain = canExplainSnapshot(target, visible, runtime, stale, open, deadline);
  const explain = (msg?: string, incHist = true, ctrls?: AgentControl[]) =>
    canExplain ? explainReview(target, visible, runtime, shared, setStored, dialogue.ask, incHist, msg, ctrls) : undefined;
  const curPending = pending !== null && pending.key === key && pending === ref.current;
  return {
    run, explain, canExplain, current: visible, refreshing: Boolean(curPending && pending.background),
    previous: !localOnly && stored && (stored.key !== key || (stale && !keepStale)) ? stored.label : undefined,
    dialogue, explanation: stale && !keepStale ? undefined : dialogue.exchanges[dialogue.exchanges.length - 1]?.reply,
    pending: curPending && !pending.background ? pending.mode : undefined,
  };
}

function useLocalReview(key: string | undefined, run: () => unknown) {
  const latest = useRef(run);
  useLayoutEffect(() => { latest.current = run; });
  useEffect(() => {
    if (!key) return;
    const timer = window.setTimeout(() => latest.current(), 200);
    return () => window.clearTimeout(timer);
  }, [key]);
}

type Store<T> = (value: T | undefined) => void;
type ReviewRequest = {
  key?: string;
  ref: React.RefObject<RequestState | null>;
  setPending: (request: RequestState | null) => void;
  occupied: boolean;
};

function foreground(
  request: ReviewRequest, mode: RequestState["mode"], background: boolean,
  work: (signal: AbortSignal, key: string) => Promise<void>,
) {
  if (!request.key || request.occupied || request.ref.current) return;
  const entry: RequestState = { key: request.key, mode, background, controller: new AbortController() };
  request.ref.current = entry;
  request.setPending(entry);
  return work(entry.controller.signal, entry.key).finally(() => {
    if (request.ref.current === entry) {
      request.ref.current = null;
      request.setPending(null);
    }
  });
}

function loadLocal(
  target: RegisteredReview | undefined, request: ReviewRequest, store: Store<StoredReview>,
  clear: (() => void) | undefined, autoRearm: boolean, refreshOnExpiry: React.RefObject<boolean>,
) {
  if (!target) return;
  return foreground(request, "local", !clear, async (signal, key) => {
    clear?.();
    if (!("selection" in target)) {
      store({ key, label: target.label, snapshot: localSnapshot(target, "ready") });
      return;
    }
    let snapshot: ReviewSnapshot | undefined;
    try { snapshot = (await agentApi.review(target.selection, signal)).review; } catch { snapshot = undefined; }
    if (!signal.aborted) {
      const next = snapshot ?? localSnapshot(target, "unavailable");
      if (autoRearm && next.status === "ready") refreshOnExpiry.current = true;
      store({ key, label: target.label, snapshot: next });
    }
  });
}

function explainReview(
  target: RegisteredReview | undefined, current: ReviewSnapshot | undefined, runtime: AgentStatus | undefined,
  request: ReviewRequest, store: Store<StoredReview>, ask: ReturnType<typeof useReviewDialogue>["ask"],
  includeHistory: boolean, message?: string, controls?: AgentControl[],
) {
  if (!target || !("selection" in target) || !current?.review_id || !runtime) return;
  const { selection } = target;
  const reviewId = current.review_id;
  const starter = current.findings.some((finding) => finding.code === "setup_comparison_objection")
    ? "Why is this setup weaker, and what evidence supports or contradicts that reading?"
    : "Explain what matters in this review, the evidence for it, and what to check next.";
  return foreground(request, "explanation", false, (signal, key) => ask(message?.trim() || starter, {
    signal, selection, reviewId, controls, connection: runtime.settings.connection,
    changed: snapshot => store({ key, label: target.label, snapshot }),
  }, includeHistory));
}
