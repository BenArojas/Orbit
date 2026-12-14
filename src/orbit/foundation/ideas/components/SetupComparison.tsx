import { Button } from "@ui-sdk/react/button";
import type { ChallengeControl, ChallengeFactorKey, ChallengeHighlight } from "@/types/setupChallenge";
import type { ComparisonCase, ComparisonFact, SetupComparisonProps } from "@/types/setupComparison";
import { SetupChallenge } from "./SetupChallenge";

function formatSectorPp(value: number | null): string {
  if (value === null) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(1)} pp`;
}

function formatDistance(fact: ComparisonFact): string {
  if (fact.distanceState === "delayed") return "Delayed";
  if (fact.distanceState !== "live" || fact.distancePct === null) return "—";
  const sign = fact.distancePct >= 0 ? "+" : "";
  return `${sign}${fact.distancePct.toFixed(2)}%`;
}

function formatCutoff(activeCase: ComparisonCase): string {
  const { dailyAsOf, intradayAsOf } = activeCase.coverage;
  if (activeCase.playbookId === "orb" && intradayAsOf) {
    return dailyAsOf
      ? `Completed intraday (${intradayAsOf}) · Daily (${dailyAsOf})`
      : `Completed intraday (${intradayAsOf})`;
  }
  return dailyAsOf ? `Completed daily bars (${dailyAsOf})` : "Completed daily bars";
}

function highestNumeric(values: readonly (number | null)[]): number | null {
  const nums = values.filter((v): v is number => typeof v === "number");
  if (nums.length < 2) return null;
  const max = Math.max(...nums);
  const min = Math.min(...nums);
  return max > min ? max : null;
}

function findHighlight(
  highlights: readonly ChallengeHighlight[],
  conid: number,
  factor: ChallengeFactorKey,
): ChallengeHighlight | undefined {
  return highlights.find((h) => h.conid === conid && h.factor === factor);
}

function ComparisonTableHead({ facts }: { facts: readonly ComparisonFact[] }) {
  return (
    <thead>
      <tr>
        <th scope="col">Factor</th>
        {facts.map((fact) => (
          <th key={fact.conid} scope="col" className={fact.selected ? "is-selected" : undefined}>
            <span className="setup-comparison-col-sym">{fact.symbol}</span>
            {fact.selected && <span className="setup-comparison-tag">Selected</span>}
            {!fact.selected && fact.rankedFirst && (
              <span className="setup-comparison-tag" data-tone="rank">Ranked #1</span>
            )}
          </th>
        ))}
      </tr>
    </thead>
  );
}

function StrengthCell({
  fact,
  value,
  isLead,
  highlight,
}: {
  fact: ComparisonFact;
  value: string;
  isLead: boolean;
  highlight?: ChallengeHighlight;
}) {
  return (
    <td
      className={fact.selected ? "is-selected" : undefined}
      data-lead={!highlight && isLead ? "true" : undefined}
      data-challenge={highlight?.tone}
      aria-label={highlight ? `${value}, ${highlight.label}` : undefined}
    >
      {value}
      {highlight && <span className="sr-only"> ({highlight.label})</span>}
    </td>
  );
}

function StrengthRows({ facts, historical, highlights, reviewed }: {
  facts: readonly ComparisonFact[];
  historical: boolean;
  highlights: readonly ChallengeHighlight[];
  reviewed: boolean;
}) {
  const activeHighlights = historical ? [] : highlights;
  const bestSector = historical || reviewed ? null : highestNumeric(facts.map((f) => f.sectorStrength5d));
  const bestRs = historical || reviewed ? null : highestNumeric(facts.map((f) => f.rsPercentile));
  return (
    <>
      <tr>
        <th scope="row">Sector vs SPY · 5D</th>
        {facts.map((fact) => (
          <StrengthCell
            key={fact.conid}
            fact={fact}
            value={formatSectorPp(fact.sectorStrength5d)}
            isLead={bestSector !== null && fact.sectorStrength5d === bestSector}
            highlight={findHighlight(activeHighlights, fact.conid, "sector")}
          />
        ))}
      </tr>
      <tr>
        <th scope="row">Published RS</th>
        {facts.map((fact) => (
          <StrengthCell
            key={fact.conid}
            fact={fact}
            value={fact.rsPercentile !== null ? String(fact.rsPercentile) : "—"}
            isLead={bestRs !== null && fact.rsPercentile === bestRs}
            highlight={findHighlight(activeHighlights, fact.conid, "rs")}
          />
        ))}
      </tr>
    </>
  );
}

function ComparisonTableBody({
  facts,
  ruleLabel,
  historical,
  highlights,
  reviewed,
}: {
  facts: readonly ComparisonFact[];
  ruleLabel: string;
  historical: boolean;
  highlights: readonly ChallengeHighlight[];
  reviewed: boolean;
}) {
  return (
    <tbody>
      <StrengthRows facts={facts} historical={historical} highlights={highlights} reviewed={reviewed} />
      <tr>
        <th scope="row">Distance to level</th>
        {facts.map((fact) => (
          <td
            key={fact.conid}
            className={fact.selected ? "is-selected" : undefined}
            data-muted={fact.distanceState !== "live" ? "true" : undefined}
          >
            {formatDistance(fact)}
          </td>
        ))}
      </tr>
      <tr>
        <th scope="row">{ruleLabel}</th>
        {facts.map((fact) => (
          <td key={fact.conid} className={fact.selected ? "is-selected" : undefined}>
            {historical ? "Previous pass" : fact.playbookResult}
          </td>
        ))}
      </tr>
    </tbody>
  );
}

function ComparisonTable({
  activeCase,
  dimmed,
  challenge,
}: {
  activeCase: ComparisonCase;
  dimmed: boolean;
  challenge?: ChallengeControl;
}) {
  const ruleLabel = activeCase.playbookName ? `${activeCase.playbookName} rule` : "Playbook rule";
  return (
    <div className="setup-comparison-table-wrap">
      <table
        className="setup-comparison-table"
        data-dimmed={dimmed || undefined}
        aria-label="Setup comparison table"
      >
        <ComparisonTableHead facts={activeCase.facts} />
        <ComparisonTableBody
          facts={activeCase.facts}
          ruleLabel={ruleLabel}
          historical={dimmed}
          highlights={challenge?.highlights ?? []}
          reviewed={Boolean(!dimmed && challenge?.reviewed)}
        />
      </table>
    </div>
  );
}

function ComparisonNotes({ comparison, challenge, closeRef }: SetupComparisonProps) {
  const { activeCase, status, changeReason, refresh } = comparison;
  const update = () => {
    if (challenge?.state.kind === "server_changed") challenge.dismiss();
    closeRef?.current?.focus();
    refresh();
  };
  if (status === "changed") {
    return (
      <div className="setup-comparison-changed" role="status">
        <h3>Evidence changed</h3>
        <p>{changeReason ?? "Underlying scan evidence changed since this comparison opened."}</p>
        <div className="setup-comparison-changed-actions">
          <Button type="button" className="setup-comparison-refresh" onClick={update}>
            Refresh comparison
          </Button>
        </div>
      </div>
    );
  }
  return (
    <>
      {!challenge?.reviewed && activeCase.whyFirst && (
        <div className="setup-comparison-note">
          <strong>{activeCase.selected?.rankedFirst ? "Why first?" : "Why this order?"}</strong>
          <p>{activeCase.whyFirst}</p>
        </div>
      )}
      {challenge && <SetupChallenge challenge={challenge} onRefresh={update} />}
      {activeCase.limitations.length > 0 && (
        <ul className="setup-comparison-limits" aria-label="Comparison limitations">
          {activeCase.limitations.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
    </>
  );
}

export function SetupComparison({ comparison, challenge, closeRef }: SetupComparisonProps) {
  const { activeCase, status, close } = comparison;
  const isChanged = status === "changed";
  const subtitle = [activeCase.playbookName, formatCutoff(activeCase)].filter(Boolean).join(" · ");
  return (
    <section className="setup-comparison-pane" aria-label="Compare setups">
      <header className="setup-comparison-head">
        <div>
          <h2>Compare setups</h2>
          <p className="setup-comparison-sub">{isChanged && "Previous scan · "}{subtitle}</p>
        </div>
        <button
          ref={closeRef}
          type="button"
          className="setup-comparison-close"
          onClick={close}
          aria-label="Close setup comparison"
        >
          Close ×
        </button>
      </header>

      {activeCase.facts.length > 0 ? (
        <ComparisonTable activeCase={activeCase} dimmed={isChanged} challenge={challenge} />
      ) : (
        <div className="setup-comparison-note">
          <strong>No comparable peers</strong>
          <p>{activeCase.headline}</p>
        </div>
      )}

      <ComparisonNotes comparison={comparison} challenge={challenge} closeRef={closeRef} />
      <p className="setup-comparison-scope">
        Only these setups are compared. Distance to a level does not measure reward or risk.
      </p>
    </section>
  );
}
