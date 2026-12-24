import type { SeverityLabel } from "@/types/agentDock";

/** Maps a finding or coaching severity to a short coloured word. Info-level items get no label. */
export function severityLabel(severity: string): SeverityLabel | null {
  if (severity === "warning" || severity === "warn") return { text: "Watch", tone: "warn" };
  if (severity === "risk" || severity === "error") return { text: "Risk", tone: "down" };
  return null;
}
