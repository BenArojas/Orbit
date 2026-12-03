import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import type { GuideSectionId, GuideViewMode } from "@/types/guide";
import { GUIDE_SECTIONS, GUIDE_TOPICS } from "../guide/content";
import { collectGuideShortcuts, filterGuideTopics, isGuideSectionId } from "../guide/guideSearch";
import { GuideSearchBar } from "../guide/components/GuideSearchBar";
import { GuideToc } from "../guide/components/GuideToc";
import { GuideTopicCard } from "../guide/components/GuideTopicCard";
import { ShortcutReference } from "../guide/components/ShortcutReference";
import "../guide/guide.css";

function GuideEmpty({ query, onReset }: { query: string; onReset: () => void }) {
  return <section className="foundation-card">
    <div className="foundation-empty">
      <span className="empty-orbit" aria-hidden="true">◎</span>
      <h2>No guide topics match “{query}”</h2>
      <p>Try searching by screen name, guardrail, or keyboard shortcut.</p>
      <button type="button" onClick={onReset}>Show all topics</button>
    </div>
  </section>;
}

export default function Guide() {
  const [params, setParams] = useSearchParams();
  const [query, setQuery] = useState("");
  const [viewMode, setViewMode] = useState<GuideViewMode>("visual");
  const rawSection = params.get("section");
  const activeSection: GuideSectionId | "all" = isGuideSectionId(rawSection) ? rawSection : "all";

  const result = useMemo(
    () => filterGuideTopics(GUIDE_TOPICS, { query, section: activeSection }),
    [query, activeSection],
  );
  const shortcuts = useMemo(() => collectGuideShortcuts(GUIDE_TOPICS), []);

  const setSection = (next: GuideSectionId | "all") => {
    const updated = new URLSearchParams(params);
    if (next === "all") updated.delete("section");
    else updated.set("section", next);
    setParams(updated, { replace: true });
  };

  return <div className="workspace-content guide-workspace">
    <header className="screen-heading">
      <h1>How Orbit works.</h1>
      <p>Every workspace, safety boundary, and shortcut in one offline reference. Press <kbd>?</kbd> anywhere to jump straight to the guide for your current screen.</p>
    </header>
    <GuideSearchBar
      query={query}
      activeSection={activeSection}
      viewMode={viewMode}
      sections={GUIDE_SECTIONS}
      countsBySection={result.countsBySection}
      totalCount={result.totalCount}
      onQueryChange={setQuery}
      onSectionChange={setSection}
      onViewModeChange={setViewMode}
    />
    <div className="guide-layout">
      <GuideToc
        sections={GUIDE_SECTIONS}
        topics={result.topics}
        activeSection={activeSection}
        onSelectSection={setSection}
      />
      <div className="guide-main">
        {result.topics.length === 0 ? (
          <GuideEmpty query={query} onReset={() => { setQuery(""); setSection("all"); }} />
        ) : (
          GUIDE_SECTIONS.map((section) => {
            const items = result.topics.filter((topic) => topic.section === section.id);
            if (items.length === 0) return null;
            return <section key={section.id} className="guide-section-group" aria-label={section.label}>
              <div className="guide-section-header">
                <h2>{section.label}</h2>
                <p>{section.description}</p>
              </div>
              {items.map((topic) => (
                <GuideTopicCard key={topic.id} topic={topic} sectionLabel={section.label} viewMode={viewMode} />
              ))}
            </section>;
          })
        )}
        <ShortcutReference shortcuts={shortcuts} />
      </div>
    </div>
  </div>;
}
