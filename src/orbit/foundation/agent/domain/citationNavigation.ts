import type { RagCitationTarget, RagSourceKind } from "@/types/agentInlineCards";

const SOURCE_LABELS: Record<RagSourceKind, string> = {
  trade: "Trade",
  debrief: "Debrief",
  playbook: "Playbook",
};

export function citationSourceLabel(kind: RagSourceKind): string {
  return SOURCE_LABELS[kind];
}

export function citationRoute(target: RagCitationTarget): string {
  if (target.kind === "trade") {
    const params = new URLSearchParams({ planId: target.source_id });
    if (target.symbol) params.set("symbol", target.symbol);
    return `/review?${params.toString()}`;
  }
  if (target.kind === "debrief") {
    const date = target.session_date || target.source_id;
    return `/review?${new URLSearchParams({ debriefDate: date }).toString()}`;
  }
  const pb = target.playbook_id || target.source_id;
  return `/settings?${new URLSearchParams({ tab: "playbooks", playbook: pb }).toString()}`;
}
