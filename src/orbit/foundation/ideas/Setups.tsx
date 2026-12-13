import { useEffect } from "react";
import type { DiscoveryState } from "@/types/ideasDiscovery";
import type { Candidate } from "./api";
import { SectorRotationStrip } from "./SectorRotationStrip";
import { DiscoveryShortlist } from "./components/DiscoveryShortlist";
import { SetupPreview } from "./components/SetupPreview";
import { DiscoveryControls } from "./components/DiscoveryControls";
import "./discovery.css";

type OpenCandidate = (name: Candidate, compare?: boolean) => void;
type AskAboutSetup = (candidate: Candidate, evidence?: string) => void;

export function Setups({
  discovery,
  open,
  onAskAboutSetup,
  onInspectSymbol,
}: {
  discovery: DiscoveryState;
  open: OpenCandidate;
  onAskAboutSetup?: AskAboutSetup;
  onInspectSymbol?: (symbol: string | null) => void;
}) {
  const inspectedSymbol = discovery.selectedRow?.candidate.symbol ?? null;
  useEffect(() => {
    onInspectSymbol?.(inspectedSymbol);
  }, [inspectedSymbol, onInspectSymbol]);

  return (
    <div className="discovery-setups-view">
      <div className="sr-only" role="status" aria-live="polite">
        {discovery.announcement}
      </div>

      {discovery.sectors.length > 0 && (
        <SectorRotationStrip
          mode="compact"
          rows={discovery.sectors}
          selectedSymbol={discovery.filters.sector}
          onSelect={discovery.setSector}
          connectionId={discovery.connectionId}
        />
      )}

      <section className="discovery-split" aria-label="Setup shortlist and preview">
        <DiscoveryShortlist discovery={discovery} />
        <SetupPreview discovery={discovery} open={open} onAskAboutSetup={onAskAboutSetup} />
      </section>

      <DiscoveryControls discovery={discovery} variant="footer" />
    </div>
  );
}
