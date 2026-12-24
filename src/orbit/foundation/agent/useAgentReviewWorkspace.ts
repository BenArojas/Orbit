import { useCallback, useId, useLayoutEffect, useRef, useState } from "react";
import { useOutletContext } from "react-router-dom";
import type { WorkspaceHandlers } from "@/types/agentActions";
import type { RegisteredReview, WorkspaceReview } from "@/types/agentReview";
import { reviewSubjectIdentity } from "./domain/reviewSubject";
import { useWorkspaceCommands } from "./useWorkspaceCommands";

export interface AgentReviewWorkspaceContext {
  registerReview: (id: string, target: RegisteredReview | null) => void;
  openReview: (id: string) => void;
}

function subject(target?: RegisteredReview) {
  if (!target) return;
  if (!("selection" in target)) return target.id;
  const selection = target.selection;
  const ref = selection.kind === "plan" ? selection.plan_id
    : selection.kind === "scenario" ? selection.scenario_tree_id : selection.conid;
  return JSON.stringify([target.id, selection.kind, ref]);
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
  const activeSubject = subject(active);
  if (cleared && activeSubject && activeSubject !== cleared) setCleared(undefined);
  const current = activeSubject !== cleared ? active : undefined;
  const run = current && current.id === request?.id ? request.sequence : undefined;
  return {
    registerReview,
    openReview,
    current,
    run,
    clear: () => { setCleared(subject(automatic ?? active)); setRequest(undefined); },
  };
}

export function useWorkspaceReview(target: WorkspaceReview | null, handlers?: WorkspaceHandlers) {
  const context = useOutletContext<AgentReviewWorkspaceContext | undefined>();
  const id = useId();
  const identity = reviewSubjectIdentity(target);
  const payloadKey = target ? JSON.stringify(target) : null;
  const commands = useWorkspaceCommands(identity, handlers);
  const register = context?.registerReview;
  useLayoutEffect(() => {
    if (!register || !identity || !payloadKey) return;
    const value: WorkspaceReview = JSON.parse(payloadKey);
    register(id, { ...value, id, identity, commands });
  }, [id, identity, payloadKey, register, commands]);
  useLayoutEffect(() => {
    if (!register || !identity) return;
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
