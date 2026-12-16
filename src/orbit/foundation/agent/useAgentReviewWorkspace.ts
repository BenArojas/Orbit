import { useCallback, useId, useLayoutEffect, useRef, useState } from "react";
import { useOutletContext } from "react-router-dom";
import type { RegisteredReview, WorkspaceReview } from "@/types/agentReview";

export interface AgentReviewWorkspaceContext {
  registerReview: (id: string, target: RegisteredReview | null) => void;
  openReview: (id: string) => void;
}

export function useAgentReviewWorkspace(openDock: () => void) {
  const [targets, setTargets] = useState<Record<string, RegisteredReview>>({});
  const [request, setRequest] = useState<{ id: string; sequence: number }>();
  const requestSequence = useRef(0);
  const [cleared, setCleared] = useState<string>();
  const registerReview = useCallback((id: string, target: RegisteredReview | null) => {
    setTargets((current) => {
      if (target) return { ...current, [id]: target };
      if (!current[id]) return current;
      const next = { ...current };
      delete next[id];
      return next;
    });
  }, []);
  function openReview(id: string) {
    openDock();
    setCleared(undefined);
    setRequest({ id, sequence: ++requestSequence.current });
  }
  const automatic = Object.values(targets).filter((target) => target.automatic != null)
    .sort((a, b) => (b.automatic ?? 0) - (a.automatic ?? 0))[0];
  const requested = request && targets[request.id];
  const active = automatic && (automatic.automatic ?? 0) >= 20 ? automatic : requested ?? automatic;
  if (cleared && active && active.identity !== cleared) setCleared(undefined);
  const current = active?.identity !== cleared ? active : undefined;
  const run = current && current.id === request?.id ? request.sequence : undefined;
  return { registerReview, openReview, current, run,
    clear: () => { setCleared(automatic?.identity ?? active?.identity); setRequest(undefined); } };
}

export function useWorkspaceReview(target: WorkspaceReview | null) {
  const context = useOutletContext<AgentReviewWorkspaceContext | undefined>();
  const id = useId();
  const identity = target ? JSON.stringify(target) : null;
  const register = context?.registerReview;
  useLayoutEffect(() => {
    if (!register || !identity) return;
    const value: WorkspaceReview = JSON.parse(identity);
    register(id, { ...value, id, identity });
    return () => register(id, null);
  }, [id, identity, register]);
  return { id, open: context?.openReview && target ? () => context.openReview(id) : undefined };
}

export function reviewEvidenceElement(id: string, field: string | null, node: string | null) {
  const root = document.getElementById(id);
  if (!root) return null;
  const scoped = node ? root.querySelector<HTMLElement>(`[data-review-node="${CSS.escape(node)}"]`) : root;
  const anchor = (field ? scoped?.querySelector<HTMLElement>(`[data-review-field="${CSS.escape(field)}"]`) : scoped) ?? root;
  return anchor.matches("input, select, button, textarea, [tabindex]") ? anchor
    : anchor.querySelector<HTMLElement>("input, select, button, textarea, [tabindex]") ?? root;
}
