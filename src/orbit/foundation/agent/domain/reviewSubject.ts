import type { RegisteredReview, WorkspaceReview } from "@/types/agentReview";

/**
 * Compute a semantic identity string for a WorkspaceReview that omits volatile
 * quote/scanner timestamps and rotating snapshot/sector/chart references.
 * That prevents 5s quote ticks and 20s scanner sweeps from resetting the active
 * review state or wiping dialogue while keeping actual user selection changes reactive.
 */
export function reviewSubjectIdentity(target: WorkspaceReview | null | undefined): string | null {
  if (!target) return null;
  if (!("selection" in target)) {
    return JSON.stringify(["local", target.label, target.evidenceKey ?? null, target.findings]);
  }
  const sel = target.selection;
  switch (sel.kind) {
    case "plan":
      return JSON.stringify(["plan", sel.plan_id, sel.revision, target.evidenceKey ?? null]);
    case "scenario":
      return JSON.stringify(["scenario", sel.scenario_tree_id, sel.revisions, sel.updated_at]);
    case "setup":
    case "chart":
      return JSON.stringify([
        sel.kind,
        sel.conid,
        sel.connection_id ?? null,
        sel.timeframe ?? null,
        sel.playbook_id ?? null,
        sel.source ?? null,
        sel.include_extended ?? false,
        sel.peer_refs ?? [],
        Boolean(sel.selected_ref),
        Boolean(sel.chart_ref),
      ]);
  }
}

export function isLocalDraftReview(target: RegisteredReview | WorkspaceReview | undefined): boolean {
  return Boolean(target && !("selection" in target));
}
