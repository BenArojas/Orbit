import { Search, X } from "lucide-react";
import type { GuideSection, GuideSectionId, GuideViewMode } from "@/types/guide";

function ViewModeSwitch({ mode, onChange }: { mode: GuideViewMode; onChange: (next: GuideViewMode) => void }) {
  return <div className="guide-mode-switch" role="group" aria-label="Guide detail level">
    <button type="button" aria-pressed={mode === "visual"} onClick={() => onChange("visual")}>Quick visuals</button>
    <button type="button" aria-pressed={mode === "detailed"} onClick={() => onChange("detailed")}>Full steps</button>
  </div>;
}

export function GuideSearchBar({
  query,
  activeSection,
  viewMode,
  sections,
  countsBySection,
  totalCount,
  onQueryChange,
  onSectionChange,
  onViewModeChange,
}: {
  query: string;
  activeSection: GuideSectionId | "all";
  viewMode: GuideViewMode;
  sections: readonly GuideSection[];
  countsBySection: Readonly<Record<GuideSectionId, number>>;
  totalCount: number;
  onQueryChange: (next: string) => void;
  onSectionChange: (next: GuideSectionId | "all") => void;
  onViewModeChange: (next: GuideViewMode) => void;
}) {
  return <section className="foundation-card guide-search-card" aria-label="Search guide">
    <div className="guide-search-row">
      <div className="guide-search-field">
        <Search size={15} aria-hidden="true" />
        <input
          id="orbit-guide-search"
          type="search"
          value={query}
          aria-label="Search Orbit features"
          placeholder="Search features, guardrails, shortcuts, or workflows…"
          onChange={(event) => onQueryChange(event.target.value)}
        />
        {query && (
          <button
            type="button"
            className="guide-clear-btn"
            aria-label="Clear search"
            onClick={() => onQueryChange("")}
          >
            <X size={14} aria-hidden="true" />
          </button>
        )}
      </div>
      <span className="guide-count" aria-live="polite">
        {totalCount} {totalCount === 1 ? "topic" : "topics"}
      </span>
      <ViewModeSwitch mode={viewMode} onChange={onViewModeChange} />
    </div>
    <div className="guide-chips" role="tablist" aria-label="Guide sections">
      <button
        type="button"
        role="tab"
        aria-selected={activeSection === "all"}
        className="guide-chip"
        onClick={() => onSectionChange("all")}
      >
        All <span>{totalCount}</span>
      </button>
      {sections.map((section) => (
        <button
          key={section.id}
          type="button"
          role="tab"
          aria-selected={activeSection === section.id}
          className="guide-chip"
          onClick={() => onSectionChange(section.id)}
        >
          {section.label} <span>{countsBySection[section.id]}</span>
        </button>
      ))}
    </div>
  </section>;
}
