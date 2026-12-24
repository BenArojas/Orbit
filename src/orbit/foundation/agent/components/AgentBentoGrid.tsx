import type { BentoMetricTile } from "@/types/agentDock";

export interface AgentBentoGridProps {
  tiles: readonly BentoMetricTile[];
  ariaLabel: string;
}

export function AgentBentoGrid({ tiles, ariaLabel }: AgentBentoGridProps) {
  if (!tiles.length) return null;
  return (
    <div className="agent-bento-grid" role="group" aria-label={ariaLabel}>
      {tiles.map((tile) => (
        <div key={tile.id} className="agent-bento-tile" data-tone={tile.tone ?? "neutral"}>
          <span className="agent-bento-label">{tile.label}</span>
          <strong className="agent-bento-value" data-mono={tile.mono ? "true" : undefined}>
            {tile.value}
          </strong>
          {tile.sublabel && <span className="agent-bento-sublabel">{tile.sublabel}</span>}
        </div>
      ))}
    </div>
  );
}
