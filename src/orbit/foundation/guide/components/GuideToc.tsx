import type { GuideSection, GuideSectionId, GuideTopic } from "@/types/guide";

export function GuideToc({
  sections,
  topics,
  activeSection,
  onSelectSection,
}: {
  sections: readonly GuideSection[];
  topics: readonly GuideTopic[];
  activeSection: GuideSectionId | "all";
  onSelectSection: (section: GuideSectionId | "all") => void;
}) {
  return <aside className="foundation-card guide-toc" aria-label="Guide contents">
    <h2>On this page</h2>
    <ul className="guide-toc-sections">
      {sections.map((section) => {
        const items = topics.filter((topic) => topic.section === section.id);
        if (items.length === 0) return null;
        return <li key={section.id}>
          <button
            type="button"
            className="guide-toc-section-btn"
            aria-current={activeSection === section.id ? "true" : undefined}
            onClick={() => onSelectSection(section.id)}
          >
            {section.label}
          </button>
          <ul className="guide-toc-topics">
            {items.map((topic) => (
              <li key={topic.id}>
                <a href={`#guide-${topic.id}`}>{topic.title}</a>
              </li>
            ))}
          </ul>
        </li>;
      })}
      <li>
        <a className="guide-toc-shortcuts" href="#guide-shortcuts">Keyboard shortcuts</a>
      </li>
    </ul>
  </aside>;
}
