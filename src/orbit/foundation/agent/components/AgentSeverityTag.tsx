import { severityLabel } from "../domain/severityLabel";

export function AgentSeverityTag({ severity }: { severity: string }) {
  const label = severityLabel(severity);
  if (!label) return null;
  return <span className="agent-severity" data-tone={label.tone}>{label.text}</span>;
}
