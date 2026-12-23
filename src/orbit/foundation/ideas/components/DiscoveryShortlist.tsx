import { useCallback, type KeyboardEvent } from "react";
import { Button } from "@ui-sdk/react/button";
import type { DiscoveryBucket, DiscoveryRow, DiscoveryShortlistProps } from "@/types/ideasDiscovery";
import { deferredEvidence } from "../domain/discoveryRows";
import { playbookNames } from "../api";

const BUCKETS: { id: DiscoveryBucket; label: string }[] = [
  { id: "matches", label: "Matches" },
  { id: "near", label: "Near" },
  { id: "all", label: "All" },
];

function rowPlaybookLabel(row: DiscoveryRow): { text: string; muted: boolean } {
  if (row.brokerFiltered) return { text: "Filtered out", muted: true };
  if (row.status === "matched" && row.primaryPlaybook) {
    return { text: playbookNames[row.primaryPlaybook], muted: false };
  }
  if (row.status === "near" && row.primaryPlaybook) {
    return { text: `${playbookNames[row.primaryPlaybook]} · Near`, muted: false };
  }
  if (row.errorCode === "not_in_universe") return { text: "Outside scan", muted: true };
  if (!row.evidence && deferredEvidence(row.errorCode)) return { text: "Queued", muted: true };
  if (!row.evidence && row.errorCode) return { text: "Retry pending", muted: true };
  if (row.status === "pending") return { text: "Checking…", muted: true };
  if (row.status === "missing") return { text: "Missing data", muted: true };
  return { text: "No match", muted: true };
}

function formatPrice(row: DiscoveryRow, connected: boolean): string {
  if (!connected) return "—";
  if (!row.price) return "Pending";
  if (row.price.state === "stale") return "Stale";
  if (row.price.state === "missing") return "Missing";
  return row.price.last !== null ? row.price.last.toFixed(2) : "—";
}

function formatDayMove(row: DiscoveryRow, connected: boolean): { text: string; tone: "up" | "down" | "flat" } {
  if (!connected || row.dayChangePct === null) return { text: "—", tone: "flat" };
  const sign = row.dayChangePct > 0 ? "+" : "";
  const tone = row.dayChangePct > 0 ? "up" : row.dayChangePct < 0 ? "down" : "flat";
  return { text: `${sign}${row.dayChangePct.toFixed(2)}%`, tone };
}

function emptyShortlistMessage(discovery: DiscoveryShortlistProps["discovery"], checking: boolean, incomplete: boolean) {
  const { coverage, filters } = discovery;
  if (!discovery.posture) return "Awaiting market evidence.";
  if (checking) return "Checking candidate evidence…";
  if (incomplete) {
    const summary = coverage.checked === coverage.inScope
      ? `Scan incomplete. ${coverage.missing} of ${coverage.checked} checked still need data.`
      : `Scan incomplete. ${coverage.checked} of ${coverage.inScope} checked.`;
    return filters.bucket === "all" ? summary : summary + " Open All to inspect candidates.";
  }
  if (filters.bucket === "matches") return "No verified matches in this view. Switch to Near or All to inspect candidates.";
  if (filters.bucket === "near" && !filters.sector && filters.playbook === "all") return "No near matches in this scan.";
  return "No candidates match the active sector or playbook filter.";
}

export function DiscoveryShortlist({ discovery, headingRef }: DiscoveryShortlistProps) {
  const {
    pageRows,
    visibleRows,
    page,
    pageSize,
    totalPages,
    setPage,
    selectedRow,
    selectConid,
    setInspecting,
    pendingRanking,
    acceptRanking,
    coverage,
    filters,
    setBucket,
    connected,
  } = discovery;

  const handleKeyDown = useCallback(
    (event: KeyboardEvent<HTMLDivElement>) => {
      if (!pageRows.length) return;
      const idx = pageRows.findIndex((r) => r.candidate.conid === selectedRow?.candidate.conid);
      if (event.key === "ArrowDown") {
        event.preventDefault();
        const next = pageRows[(idx + 1) % pageRows.length];
        selectConid(next.candidate.conid);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        const prev = pageRows[(idx <= 0 ? pageRows.length - 1 : idx - 1)];
        selectConid(prev.candidate.conid);
      }
    },
    [pageRows, selectedRow, selectConid],
  );

  const checking = connected && !discovery.paused && !discovery.boardError && !coverage.checked &&
    (!discovery.board || coverage.pending > 0 || coverage.deferred > 0 || coverage.failed > 0);
  const incomplete = coverage.checked < coverage.inScope || coverage.missing > 0;
  const rangeStart = visibleRows.length ? page * pageSize + 1 : 0;
  const rangeEnd = Math.min(visibleRows.length, (page + 1) * pageSize);

  return (
    <div
      className="discovery-list-pane"
      onMouseEnter={() => setInspecting(true)}
      onMouseLeave={e => setInspecting(e.currentTarget.contains(document.activeElement))}
      onFocus={() => setInspecting(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setInspecting(e.currentTarget.matches(":hover"));
      }}
    >
      <div className="discovery-list-top">
        <h2 ref={headingRef} tabIndex={-1}>Setups</h2>
        {pendingRanking && (
          <Button type="button" className="discovery-new-ranking" onClick={acceptRanking}>
            New ranking
          </Button>
        )}
        <div className="discovery-bucket-seg" role="group" aria-label="Setup bucket">
          {BUCKETS.map((b) => (
            <button
              key={b.id}
              type="button"
              aria-pressed={filters.bucket === b.id}
              onClick={() => setBucket(b.id)}
            >
              {b.label}
            </button>
          ))}
        </div>
      </div>

      <div className="discovery-table-head" aria-hidden="true">
        <span>Stock</span>
        <span>Playbook</span>
        <span>Price</span>
        <span>Day</span>
      </div>

      <div
        className="discovery-rows"
        role="listbox"
        aria-label="Shortlist setups"
        tabIndex={0}
        onKeyDown={handleKeyDown}
      >
        {pageRows.length === 0 ? (
          <div className="discovery-chart-empty" role="status" style={{ minHeight: 160 }}>
            {emptyShortlistMessage(discovery, checking, incomplete)}
          </div>
        ) : (
          pageRows.map((row) => {
            const selected = row.candidate.conid === selectedRow?.candidate.conid;
            const pb = rowPlaybookLabel(row);
            const day = formatDayMove(row, connected);
            return (
              <button
                key={row.candidate.conid}
                type="button"
                role="option"
                aria-selected={selected}
                className="discovery-row"
                onClick={() => selectConid(row.candidate.conid)}
              >
                <span className="discovery-row-stock">
                  <strong>{row.candidate.symbol}</strong>
                  <span data-kind={row.isEtf ? "etf" : row.sectorEtf ? "sector" : "unclassified"}>
                    {row.sectorEtf ?? (row.isEtf ? "ETF" : "Unclassified")}
                  </span>
                </span>
                <span className="discovery-row-playbook" data-muted={pb.muted || undefined}>
                  {pb.text}
                </span>
                <span className="discovery-row-price">{formatPrice(row, connected)}
                  {connected && row.price?.state === "delayed" && <small style={{display:"block"}}>Delayed</small>}
                </span>
                <span className="discovery-row-day" data-tone={day.tone}>{day.text}</span>
              </button>
            );
          })
        )}
      </div>

      <div className="discovery-list-foot">
        <span>
          {checking ? "Checking candidates…" : <>
            {visibleRows.length ? `${rangeStart}–${rangeEnd} of ${visibleRows.length}` : "0 results"}
            {" · "}{coverage.checked} of {coverage.inScope} checked
            {coverage.missing > 0 ? ` · ${coverage.missing} incomplete` : incomplete ? " · Partial coverage" : ""}
          </>}
        </span>
        <div className="discovery-pager">
          <button type="button" disabled={page <= 0} onClick={() => setPage(page - 1)}>
            Previous
          </button>
          <button type="button" disabled={page + 1 >= totalPages} onClick={() => setPage(page + 1)}>
            Next
          </button>
        </div>
      </div>
    </div>
  );
}
