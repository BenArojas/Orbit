import { useEffect, useMemo, useRef } from "react";
import type { DiscoveryState } from "@/types/ideasDiscovery";
import type { SetupComparisonControl } from "@/types/setupComparison";
import type { Candidate } from "./api";
import { SectorRotationStrip } from "./SectorRotationStrip";
import { DiscoveryShortlist } from "./components/DiscoveryShortlist";
import { SetupPreview } from "./components/SetupPreview";
import { SetupComparison } from "./components/SetupComparison";
import { DiscoveryControls } from "./components/DiscoveryControls";
import { useSetupComparison } from "./useSetupComparison";
import "./discovery.css";
import "./setupComparison.css";

type OpenCandidate = (name: Candidate, compare?: boolean) => void;
type AskAboutSetup = (candidate: Candidate, evidence?: string) => void;

function useComparisonFocus(
  expanded: boolean,
  close: () => void,
  closeRef: React.RefObject<HTMLButtonElement | null>,
  triggerRef: React.RefObject<HTMLButtonElement | null>,
  headingRef: React.RefObject<HTMLHeadingElement | null>,
) {
  const wasExpandedRef = useRef(false);

  useEffect(() => {
    if (expanded) {
      wasExpandedRef.current = true;
      closeRef.current?.focus();
    } else if (wasExpandedRef.current) {
      wasExpandedRef.current = false;
      if (triggerRef.current && document.contains(triggerRef.current)) {
        triggerRef.current.focus();
      } else {
        headingRef.current?.focus();
      }
    }
  }, [expanded, closeRef, triggerRef, headingRef]);

  useEffect(() => {
    if (!expanded) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) {
        e.preventDefault();
        close();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [expanded, close]);
}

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

  const comparison = useSetupComparison(discovery);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  useComparisonFocus(comparison.expanded, comparison.close, closeRef, triggerRef, headingRef);

  const comparisonControl = useMemo<SetupComparisonControl>(
    () => ({
      expanded: comparison.expanded,
      status: comparison.status,
      headline: comparison.activeCase.headline,
      counterpoint: comparison.activeCase.counterpoint,
      limitations: comparison.activeCase.limitations,
      canExpand: comparison.canExpand,
      compareCount: comparison.compareCount,
      changeReason: comparison.changeReason,
      expand: comparison.expand,
      refresh: comparison.refresh,
      triggerRef,
    }),
    [comparison],
  );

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

      <section
        className={comparison.expanded ? "discovery-split discovery-split-comparing" : "discovery-split"}
        aria-label={comparison.expanded ? "Setup preview and comparison" : "Setup shortlist and preview"}
      >
        {!comparison.expanded && (
          <DiscoveryShortlist key="shortlist" discovery={discovery} headingRef={headingRef} />
        )}
        <SetupPreview
          key="preview"
          discovery={discovery}
          open={open}
          onAskAboutSetup={onAskAboutSetup}
          comparison={comparisonControl}
        />
        {comparison.expanded && (
          <SetupComparison key="comparison" comparison={comparison} closeRef={closeRef} />
        )}
      </section>

      <DiscoveryControls discovery={discovery} variant="footer" />
    </div>
  );
}
