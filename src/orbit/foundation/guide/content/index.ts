import type { GuideSection, GuideTopic } from "@/types/guide";
import { GETTING_STARTED_TOPICS } from "./gettingStarted";
import { IDEAS_TOPICS } from "./ideasGuide";
import { PLANS_TOPICS } from "./plansGuide";
import { LIVE_TOPICS } from "./liveGuide";
import { REVIEW_TOPICS } from "./reviewGuide";
import { AGENT_SAFETY_TOPICS } from "./agentSafetyGuide";

export const GUIDE_SECTIONS: readonly GuideSection[] = [
  {
    id: "start",
    label: "Start here",
    description: "Core Orbit loop, paper broker setup, themes, and global navigation.",
    routePrefix: "/settings",
  },
  {
    id: "ideas",
    label: "Ideas",
    description: "Market stance, playbooks, Leaders, watchlists, live charts, Compare, and alerts.",
    routePrefix: "/ideas",
  },
  {
    id: "plans",
    label: "Plans",
    description: "Chart-side drafting, risk sizing, Watch Price streaming, single-leg options, and arming.",
    routePrefix: "/plans",
  },
  {
    id: "live",
    label: "Live",
    description: "Stop rail, one-click protection, widening checks, Target 1 forks, partial fills, and Flatten.",
    routePrefix: "/live",
  },
  {
    id: "review",
    label: "Review",
    description: "Durable trade stories, playbook R stats, unmatched activity, and Agent memory.",
    routePrefix: "/review",
  },
  {
    id: "agent",
    label: "Agent & Safety",
    description: "API-key providers, Keychain privacy, screenshot drafts, live check-ins, and hard boundaries.",
  },
];

export const GUIDE_TOPICS: readonly GuideTopic[] = [
  ...GETTING_STARTED_TOPICS,
  ...IDEAS_TOPICS,
  ...PLANS_TOPICS,
  ...LIVE_TOPICS,
  ...REVIEW_TOPICS,
  ...AGENT_SAFETY_TOPICS,
];
