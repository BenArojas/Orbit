import type { BentoMetricTile } from "@/types/agentDock";

export interface AgentBentoGridProps {
  tiles: readonly BentoMetricTile[];
  ariaLabel: string;
}

/** Plain label/value summary list. `tone` colours the value text only. */
export function AgentBentoGrid({ tiles, ariaLabel }: AgentBentoGridProps) {
  if (!tiles.length) return null;
  return (
    <dl className="agent-bento-grid" aria-label={ariaLabel}>
      {tiles.map((tile) => (
        <div key={tile.id} className="agent-bento-tile" data-tone={tile.tone ?? "neutral"}>
          <dt className="agent-bento-label">{tile.label}</dt>
          <dd className="agent-bento-value" data-mono={tile.mono ? "true" : undefined}>{tile.value}</dd>
          {tile.sublabel && <dd className="agent-bento-sublabel">{tile.sublabel}</dd>}
        </div>
      ))}
    </dl>
  );
}
