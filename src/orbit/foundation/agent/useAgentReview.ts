import type { AgentControl } from "@/types/agentControls";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { agentApi } from "@/services/agentApi";
import { useReviewDialogue } from "./useReviewDialogue";
import type { AgentStatus } from "@/types/agent";
import type { RegisteredReview, ReviewSnapshot } from "@/types/agentReview";

interface StoredReview { key: string; label: string; snapshot: ReviewSnapshot }
interface RequestState {
  key: string;
  mode: "local" | "explanation";
  controller: AbortController;
}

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

export function useAgentReview(target: RegisteredReview | undefined, broker: string | undefined, runtime: AgentStatus | undefined, occupied: boolean, open = false) {
  const key = useReviewKey(target, broker, runtime);
  const ref = useRef<RequestState | null>(null);
  const refreshOnExpiry = useRef(false);
  const [stored, setStored] = useState<StoredReview>();
  const [pending, setPending] = useState<RequestState | null>(null);
  useLayoutEffect(() => () => {
    ref.current?.controller.abort();
    ref.current = null;
    refreshOnExpiry.current = false;
  }, [key]);
  const current = key && stored?.key === key ? stored.snapshot : undefined;
  const dialogue = useReviewDialogue(key, current?.review_id);
  const deadline = current?.valid_until ? Date.parse(current.valid_until) : NaN;
  const shared = { key, ref, setPending, occupied };
  const load = () => loadLocal(target, shared, setStored, dialogue.clear);
  const run = () => {
    const request = load();
    if (request) refreshOnExpiry.current = true;
    return request;
  };
  const stale = useReviewExpiry(key, deadline, occupied, () => {
    ref.current?.controller.abort();
    ref.current = null;
    setPending(null);
    if (refreshOnExpiry.current) {
      refreshOnExpiry.current = false;
      void load();
    }
  });
  useLocalReview(open && !occupied && !current && !stale && pending?.key !== key ? key : undefined, run);
  const canExplain = !stale && current?.status === "ready" && !!current.review_id && runtime?.credential === "configured";
  const explain = (message?: string, includeHistory = true, controls?: AgentControl[]) => canExplain && !(deadline <= Date.now())
    ? explainReview(target, current, runtime, shared, setStored, dialogue.ask, includeHistory, message, controls) : undefined;
  return {
    run, explain, canExplain, current: stale ? undefined : current,
    previous: stored && (stored.key !== key || stale) ? stored.label : undefined,
    dialogue, explanation: stale ? undefined : dialogue.exchanges[dialogue.exchanges.length - 1]?.reply,
    pending: pending?.key === key && pending === ref.current ? pending?.mode : undefined,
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

function foreground(request: ReviewRequest, mode: RequestState["mode"], work: (
  signal: AbortSignal, key: string,
) => Promise<void>) {
  if (!request.key || request.occupied || request.ref.current) return;
  const entry = { key: request.key, mode, controller: new AbortController() };
  request.ref.current = entry;
  request.setPending(entry);
  return work(entry.controller.signal, entry.key).finally(() => {
    if (request.ref.current === entry) {
      request.ref.current = null;
      request.setPending(null);
    }
  });
}

function loadLocal(target: RegisteredReview | undefined, request: ReviewRequest, store: Store<StoredReview>, clear: () => void) {
  if (!target) return;
  return foreground(request, "local", async (signal, key) => {
    clear();
    if (!("selection" in target)) {
      store({ key, label: target.label, snapshot: localSnapshot(target, "ready") });
      return;
    }
    let snapshot: ReviewSnapshot | undefined;
    try {
      snapshot = (await agentApi.review(target.selection, signal)).review;
    } catch {
      snapshot = undefined;
    }
    if (!signal.aborted) store({ key, label: target.label, snapshot: snapshot ?? localSnapshot(target, "unavailable") });
  });
}

function explainReview(target: RegisteredReview | undefined, current: ReviewSnapshot | undefined, runtime: AgentStatus | undefined,
  request: ReviewRequest, store: Store<StoredReview>, ask: ReturnType<typeof useReviewDialogue>["ask"], includeHistory: boolean, message?: string, controls?: AgentControl[]) {
  if (!target || !("selection" in target) || !current?.review_id || !runtime) return;
  const { selection } = target;
  const reviewId = current.review_id;
  const starter = current.findings.some((finding) => finding.code === "setup_comparison_objection")
    ? "Why is this setup weaker, and what evidence supports or contradicts that reading?"
    : "Explain what matters in this review, the evidence for it, and what to check next.";
  const question = message?.trim() || starter;
  return foreground(request, "explanation", (signal, key) => ask(question, {
    signal, selection, reviewId, controls, connection: runtime.settings.connection,
    changed: snapshot => store({ key, label: target.label, snapshot }),
  }, includeHistory));
}
