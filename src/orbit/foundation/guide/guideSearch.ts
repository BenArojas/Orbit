import type {
  GuideFilterInput,
  GuideSearchResult,
  GuideSectionId,
  GuideShortcut,
  GuideTopic,
} from "@/types/guide";

const ROUTE_SECTION_MAP: ReadonlyArray<readonly [string, GuideSectionId]> = [
  ["/themes", "ideas"],
  ["/ideas", "ideas"],
  ["/plans", "plans"],
  ["/live", "live"],
  ["/review", "review"],
  ["/settings", "start"],
];

export function sectionForPathname(pathname: string): GuideSectionId | "all" {
  const normalized = pathname.toLowerCase();
  for (const [prefix, section] of ROUTE_SECTION_MAP) {
    if (normalized === prefix || normalized.startsWith(`${prefix}/`)) return section;
  }
  return "all";
}

export function isGuideSectionId(value: string | null): value is GuideSectionId {
  return value === "start" || value === "ideas" || value === "plans"
    || value === "live" || value === "review" || value === "agent";
}

function topicSearchBlob(topic: GuideTopic): string {
  const calloutText = (topic.callouts ?? []).map((c) => `${c.label} ${c.body}`);
  const shortcutText = (topic.shortcuts ?? []).map((s) => `${s.keys.join(" ")} ${s.action} ${s.scope}`);
  return [
    topic.title,
    topic.summary,
    ...topic.keywords,
    ...topic.steps,
    ...calloutText,
    ...shortcutText,
  ].join(" ").toLowerCase();
}

function matchesQuery(topic: GuideTopic, tokens: readonly string[]): boolean {
  if (tokens.length === 0) return true;
  const blob = topicSearchBlob(topic);
  return tokens.every((token) => blob.includes(token));
}

function emptyCounts(): Record<GuideSectionId, number> {
  return { start: 0, ideas: 0, plans: 0, live: 0, review: 0, agent: 0 };
}

export function filterGuideTopics(
  topics: readonly GuideTopic[],
  input: GuideFilterInput,
): GuideSearchResult {
  const tokens = input.query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const queryMatches = topics.filter((topic) => matchesQuery(topic, tokens));
  const countsBySection = emptyCounts();
  for (const topic of queryMatches) countsBySection[topic.section] += 1;
  const filtered = input.section === "all"
    ? queryMatches
    : queryMatches.filter((topic) => topic.section === input.section);
  return { topics: filtered, countsBySection, totalCount: queryMatches.length };
}

export function collectGuideShortcuts(topics: readonly GuideTopic[]): readonly GuideShortcut[] {
  const seen = new Set<string>();
  const list: GuideShortcut[] = [];
  for (const topic of topics) {
    for (const shortcut of topic.shortcuts ?? []) {
      const signature = `${shortcut.scope}|${shortcut.keys.join("+")}|${shortcut.action}`;
      if (seen.has(signature)) continue;
      seen.add(signature);
      list.push(shortcut);
    }
  }
  return list;
}
