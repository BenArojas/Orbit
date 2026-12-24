import { useEffect, useMemo, useRef } from "react";
import type { WorkspaceReview } from "@/types/agentReview";
import type { DiscoveryState } from "@/types/ideasDiscovery";
import type { ChallengeAvailability } from "@/types/setupChallenge";
import type { SetupComparisonControl } from "@/types/setupComparison";
import { playbookNames, type Candidate, type PlaybookId } from "./api";
import { DiscoveryControls } from "./components/DiscoveryControls";
import { DiscoveryShortlist } from "./components/DiscoveryShortlist";
import { SetupComparison } from "./components/SetupComparison";
import { SetupPreview } from "./components/SetupPreview";
import { SectorRotationStrip } from "./SectorRotationStrip";
import { useSetupChallenge } from "./useSetupChallenge";
import { setupReviewSelection, useSetupComparison } from "./useSetupComparison";
import "./discovery.css";
import "./setupComparison.css";

type OpenCandidate = (name: Candidate, compare?: boolean) => void;
type AskAboutSetup = (candidate: Candidate, evidence?: string) => void;

function useComparisonFocus(
  expanded: boolean,
  pendingChallenge: boolean,
  cancelChallenge: () => void,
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
    const onEscape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      event.preventDefault();
      if (pendingChallenge) {
        event.stopImmediatePropagation();
        cancelChallenge();
      } else {
        close();
      }
    };
    window.addEventListener("keydown", onEscape, pendingChallenge);
    return () => window.removeEventListener("keydown", onEscape, pendingChallenge);
  }, [expanded, pendingChallenge, cancelChallenge, close]);
}

function useComparisonControls(discovery: DiscoveryState, challengeAvailability: ChallengeAvailability | null) {
  const comparison = useSetupComparison(discovery);
  const challenge = useSetupChallenge(discovery, comparison, challengeAvailability);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  useComparisonFocus(
    comparison.expanded,
    challenge.state.kind === "pending",
    challenge.cancel,
    comparison.close,
    closeRef,
    triggerRef,
    headingRef,
  );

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
      reviewed: challenge.reviewed,
      triggerRef,
    }),
    [comparison, challenge.reviewed],
  );
  return { comparison, comparisonControl, headingRef, closeRef, challenge };
}

function SetupPanes({ discovery, open, onAskAboutSetup, controls, openWatchlists, onDraftSetupPlan }: {
  discovery: DiscoveryState;
  open: OpenCandidate;
  onAskAboutSetup?: AskAboutSetup;
  openWatchlists?: (stock: Candidate) => void;
  onDraftSetupPlan?: (stock: Candidate, playbookId?: PlaybookId | null) => void;
  controls: ReturnType<typeof useComparisonControls>;
}) {
  const { comparison, comparisonControl, headingRef, closeRef, challenge } = controls;
  const row = discovery.selectedRow;
  const selection = row ? setupReviewSelection(discovery, row, comparison) : null;
  const review: WorkspaceReview | null = row && selection ? {
    label: `${row.candidate.symbol} · ${selection.playbook_id ? playbookNames[selection.playbook_id] : "Setup"}`,
    observedAt: discovery.metadataByConid.get(row.candidate.conid)?.checkedAt,
    automatic: 10, selection,
    evidenceKey: comparison.expanded ? `${comparison.status}:${comparison.activeCase.fingerprint}` : undefined,
  } : null;
  return (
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
        openWatchlists={openWatchlists}
        onDraftSetupPlan={onDraftSetupPlan}
        comparison={comparisonControl}
        review={review}
      />
      {comparison.expanded && (
        <SetupComparison
          key="comparison"
          comparison={comparison}
          challenge={challenge}
          closeRef={closeRef}
        />
      )}
    </section>
  );
}

export function Setups({
  discovery, open, onAskAboutSetup, onInspectSymbol, openWatchlists, onDraftSetupPlan, challengeAvailability = null,
}: {
  discovery: DiscoveryState;
  open: OpenCandidate;
  onAskAboutSetup?: AskAboutSetup;
  openWatchlists?: (stock: Candidate) => void;
  onDraftSetupPlan?: (stock: Candidate, playbookId?: PlaybookId | null) => void;
  onInspectSymbol?: (symbol: string | null) => void;
  challengeAvailability?: ChallengeAvailability | null;
}) {
  const inspectedSymbol = discovery.selectedRow?.candidate.symbol ?? null;
  useEffect(() => {
    onInspectSymbol?.(inspectedSymbol);
  }, [inspectedSymbol, onInspectSymbol]);

  const controls = useComparisonControls(discovery, challengeAvailability);
  return (
    <div className="discovery-setups-view">
      <div className="sr-only" role="status" aria-live="polite">
        {discovery.announcement}
      </div>

      {(discovery.connected || discovery.sectors.length > 0) && (
        <SectorRotationStrip
          mode="compact"
          rows={discovery.sectors}
          loading={discovery.sectorsLoading}
          selectedSymbol={discovery.filters.sector}
          onSelect={discovery.setSector}
          connectionId={discovery.connectionId}
        />
      )}

      <SetupPanes
        discovery={discovery}
        open={open}
        openWatchlists={openWatchlists}
        onDraftSetupPlan={onDraftSetupPlan}
        onAskAboutSetup={onAskAboutSetup}
        controls={controls}
      />

      <DiscoveryControls discovery={discovery} variant="footer" />
    </div>
  );
}
