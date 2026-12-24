import { useVisibleControls } from "../../agent/useVisibleControls";
import { useEffect, useState } from "react";
import { Button } from "@ui-sdk/react/button";
import type { CompactBar } from "@/types/marketScanner";
import type { DiscoveryRow, SetupPreviewProps } from "@/types/ideasDiscovery";
import type { AgentDraftProposal, WorkspaceReview } from "@/types/agentReview";
import { useWorkspaceReview } from "../../agent/useAgentReviewWorkspace";
import type { SetupScanRow } from "@/types/ideaSetup";
import { playbookNames, type Candidate, type PlaybookId } from "../api";
import { liveQuoteExpiry, evidenceIssue, evidenceSentence, referenceLevelInfo, setupPlaybook } from "../domain/discoveryRows";
import { SetupDetailsPane } from "../SetupDetailsPane";
import { quoteDisplay } from "../domain/quoteDisplay";

function CompactCandlesChart({
  bars,
  reference,
  referenceLabel,
}: {
  bars: readonly CompactBar[];
  reference: number | null;
  referenceLabel: string | null;
}) {
  if (!bars.length) {
    return <div className="discovery-chart-empty">Completed daily bars will appear once evidence loads.</div>;
  }
  const width = 440;
  const height = 186;
  const plotLeft = 8;
  const plotRight = 382;
  const priceTop = 18;
  const priceBottom = 132;
  const volTop = 144;
  const volBottom = 176;

  let minP = Math.min(...bars.map((b) => b.low));
  let maxP = Math.max(...bars.map((b) => b.high));
  if (reference !== null) {
    minP = Math.min(minP, reference);
    maxP = Math.max(maxP, reference);
  }
  const pad = Math.max((maxP - minP) * 0.08, 0.01);
  minP -= pad;
  maxP += pad;

  const maxV = Math.max(1, ...bars.map((b) => b.volume ?? 0));
  const stepX = (plotRight - plotLeft) / Math.max(1, bars.length);
  const candleW = Math.max(2, Math.min(6, stepX * 0.62));
  const yPrice = (p: number) => priceBottom - ((p - minP) / (maxP - minP)) * (priceBottom - priceTop);
  const yRef = reference !== null ? yPrice(reference) : null;

  return (
    <div className="discovery-chart-box">
      <svg
        className="discovery-chart-svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="Completed daily candlestick and volume preview"
      >
        <line x1={plotLeft} y1={priceTop} x2={plotRight} y2={priceTop} stroke="var(--edge)" strokeOpacity={0.5} />
        <line x1={plotLeft} y1={(priceTop + priceBottom) / 2} x2={plotRight} y2={(priceTop + priceBottom) / 2} stroke="var(--edge)" strokeOpacity={0.4} />
        <line x1={plotLeft} y1={priceBottom} x2={plotRight} y2={priceBottom} stroke="var(--edge)" strokeOpacity={0.5} />

        {yRef !== null && (
          <>
            <line
              x1={plotLeft}
              y1={yRef}
              x2={plotRight}
              y2={yRef}
              stroke="var(--c30)"
              strokeDasharray="4 3"
              strokeWidth={1.2}
            />
            {referenceLabel && (
              <text x={plotLeft + 2} y={Math.max(12, yRef - 6)} fill="var(--ink2)" fontSize={10}>
                {referenceLabel}
              </text>
            )}
            <rect x={plotRight + 4} y={yRef - 9} width={52} height={18} rx={4} fill="var(--c30)" fillOpacity={0.22} />
            <text x={plotRight + 30} y={yRef + 3.5} textAnchor="middle" fill="var(--c30)" fontSize={10} fontFamily="var(--font-mono, monospace)">
              {reference?.toFixed(2)}
            </text>
          </>
        )}

        <text x={plotRight + 52} y={priceTop + 4} textAnchor="end" fill="var(--ink2)" fontSize={10} fontFamily="var(--font-mono, monospace)">
          {maxP.toFixed(2)}
        </text>
        <text x={plotRight + 52} y={priceBottom} textAnchor="end" fill="var(--ink2)" fontSize={10} fontFamily="var(--font-mono, monospace)">
          {minP.toFixed(2)}
        </text>
        <text x={plotRight + 6} y={volBottom - 2} fill="var(--ink2)" fontSize={10}>
          Vol
        </text>

        {bars.map((bar, i) => {
          const cx = plotLeft + i * stepX + stepX / 2;
          const up = bar.close >= bar.open;
          const color = up ? "var(--up)" : "var(--down)";
          const yHigh = yPrice(bar.high);
          const yLow = yPrice(bar.low);
          const yOpen = yPrice(bar.open);
          const yClose = yPrice(bar.close);
          const bodyTop = Math.min(yOpen, yClose);
          const bodyH = Math.max(1.5, Math.abs(yClose - yOpen));
          const volH = bar.volume !== null ? Math.max(1.5, (bar.volume / maxV) * (volBottom - volTop)) : 0;
          return (
            <g key={bar.session}>
              <line x1={cx} y1={yHigh} x2={cx} y2={yLow} stroke={color} strokeWidth={1.1} />
              <rect x={cx - candleW / 2} y={bodyTop} width={candleW} height={bodyH} fill={color} rx={0.5} />
              {volH > 0 && (
                <rect
                  x={cx - candleW / 2}
                  y={volBottom - volH}
                  width={candleW}
                  height={volH}
                  fill={color}
                  fillOpacity={0.38}
                  rx={0.5}
                />
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function toSetupScanRow(row: DiscoveryRow): SetupScanRow {
  const analysis = row.evidence?.analysis;
  const complete = row.evidence?.quality === "complete" || row.status === "matched" || row.status === "no_match";
  return {
    candidate: row.asCandidate,
    analysis,
    complete,
    match: row.matchedPlaybooks[0] ?? undefined,
    near: row.nearMiss ?? undefined,
    issue: row.errorCode ? evidenceIssue(row.errorCode) : undefined,
  };
}

function EvidenceSummary({
  sentence,
  comparison,
}: {
  sentence: string;
  comparison?: SetupPreviewProps["comparison"];
}) {
  if (!comparison) {
    return <div className="discovery-evidence-box">{sentence}</div>;
  }
  const isChanged = comparison.status === "changed";
  if (!isChanged && comparison.reviewed) {
    return (
      <div className="discovery-evidence-box discovery-evidence-insight">
        <p className="setup-insight-rule setup-insight-rule-solo">{sentence}</p>
      </div>
    );
  }
  const sub = isChanged
    ? "Refresh the comparison to check the current evaluation."
    : comparison.counterpoint ?? (comparison.status === "limited" ? comparison.limitations[0] ?? null : null);

  return (
    <div className="discovery-evidence-box discovery-evidence-insight">
      <strong className="setup-insight-headline" data-tone={isChanged ? "warn" : undefined}>
        {isChanged ? "Evidence changed." : comparison.headline}
      </strong>
      {sub && <p className="setup-insight-sub">{sub}</p>}
      <p className="setup-insight-rule">{sentence}</p>
    </div>
  );
}

export function SetupPreview({ discovery, open, onAskAboutSetup, comparison, review, openWatchlists, onDraftSetupPlan }: SetupPreviewProps & {
  review?: WorkspaceReview | null;
  openWatchlists?: (stock: Candidate) => void;
  onDraftSetupPlan?: (stock: Candidate, playbookId?: PlaybookId | null) => void;
}) {
  const { selectedRow, selection, connected, activePlaybooks, posture } = discovery;
  const [whyOpen, setWhyOpen] = useState(false);
  useVisibleControls(!!selectedRow && "chartButton", !!selectedRow && !whyOpen && "whySetup",
    !!selectedRow && comparison?.canExpand && !comparison.expanded && "compareButton");
  const agentReview = useWorkspaceReview(review ?? null, selectedRow ? {
    showRules: () => setWhyOpen(true),
    openChart: () => open(selectedRow.asCandidate),
    compareSetups: connected && comparison?.canExpand && !comparison.expanded ? comparison.expand : undefined,
    openWatchlists: connected && openWatchlists ? () => openWatchlists(selectedRow.asCandidate) : undefined,
    draftSetupPlan: connected && onDraftSetupPlan
      ? (proposal?: AgentDraftProposal) => onDraftSetupPlan(selectedRow.asCandidate, proposal?.playbook_id ?? setupPlaybook(selectedRow, selection))
      : undefined,
  } : undefined);

  useEffect(() => {
    if (!whyOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setWhyOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [whyOpen]);

  if (!selectedRow) {
    return (
      <div className="discovery-preview-pane">
        <div className="discovery-chart-empty" style={{ flex: 1 }}>
          Select a setup from the shortlist to inspect its completed-bar chart and evidence.
        </div>
      </div>
    );
  }

  const activePb = setupPlaybook(selectedRow, selection);
  const inspected = selection.selectedConid === selectedRow.candidate.conid ? selection.chosenPlaybook : null;
  const ref = referenceLevelInfo(selectedRow, activePb);
  const { last: livePrice, label } = quoteDisplay(selectedRow.price, connected);
  const sentence = evidenceSentence(selectedRow, activePb);

  return (
    <article id={agentReview.id} tabIndex={-1} className="discovery-preview-pane" aria-label={`Selected setup ${selectedRow.candidate.symbol}`}>
      <header className="discovery-preview-head" data-review-field="setup" tabIndex={-1}>
        <div className="discovery-preview-title">
          <h3>{selectedRow.candidate.symbol}</h3>
          {activePb && <span className="discovery-playbook-badge">{playbookNames[activePb]}</span>}
          {selection.noLongerMatches && (
            <span className="discovery-dropped-badge">No longer matches</span>
          )}
        </div>
        <div className="discovery-preview-price">
          <strong>{livePrice !== null ? `$${livePrice.toFixed(2)}` : "—"}</strong>
          {label && <span>{label}</span>}
        </div>
      </header>

      <div className="discovery-preview-meta">
        <span>
          Daily · Completed bars
          {selectedRow.evidence?.daily_as_of ? ` (${selectedRow.evidence.daily_as_of})` : ""}
        </span>
        {connected && ref && ref.distancePct !== null && liveQuoteExpiry(selectedRow, Date.now()) !== null && (
          <span className="discovery-preview-dist">
            {ref.distancePct >= 0 ? "+" : ""}{ref.distancePct.toFixed(2)}% vs {ref.label}
          </span>
        )}
      </div>

      <CompactCandlesChart
        bars={selectedRow.evidence?.chart ?? []}
        reference={ref?.reference ?? null}
        referenceLabel={ref ? ref.label.charAt(0).toUpperCase() + ref.label.slice(1) : null}
      />

      <EvidenceSummary sentence={sentence} comparison={comparison} />

      <div className="discovery-preview-actions">
        <button
          type="button"
          className="discovery-why-link"
          aria-expanded={whyOpen}
          onClick={() => setWhyOpen((v) => !v)}
        >
          {whyOpen ? "Hide rule details" : "Why this setup?"}
        </button>
        <div className="discovery-preview-action-group">
          {comparison && comparison.canExpand && !comparison.expanded && (
            <button
              ref={comparison.triggerRef}
              type="button"
              className="setup-compare-trigger"
              onClick={comparison.expand}
            >
              Compare {comparison.compareCount}
            </button>
          )}
          {agentReview.open && <Button type="button" onClick={agentReview.open}>Review setup</Button>}
          <Button
            type="button"
            className="discovery-open-chart"
            onClick={() => open(selectedRow.asCandidate)}
          >
            Open chart
          </Button>
        </div>
      </div>

      {whyOpen && (
        <div className="discovery-why-panel" tabIndex={-1} data-review-field="rules">
          <SetupDetailsPane
            key={selectedRow.candidate.conid}
            row={toSetupScanRow(selectedRow)}
            active={activePlaybooks}
            posture={posture}
            open={open}
            onAskAboutSetup={onAskAboutSetup}
            selectedPlaybook={inspected ?? activePb}
            onPlaybookChange={discovery.setChosenPlaybook}
            onReview={agentReview.open}
          />
        </div>
      )}
    </article>
  );
}
