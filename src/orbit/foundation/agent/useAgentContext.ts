import { useState } from "react";
import type { AgentStatus, AgentWorkspace } from "@/types/agent";
import type { NativeControl } from "@/types/agentControls";
import type { RegisteredReview, ReviewSnapshot } from "@/types/agentReview";
import type { OrbitMessage } from "@/types/orbitChat";
import { agentControls } from "./domain/agentControls";
import { chatHistory } from "./domain/orbitMessages";
import { providerDisplay } from "./providerDisplay";

export function workspaceSymbol(ticker: string | null) {
  const symbol = ticker?.trim().toUpperCase();
  if (!symbol || !/^[A-Z][A-Z0-9.]{0,9}$/.test(symbol) || /^(?:D?[UF]|I)\d{5,}$/.test(symbol)) return;
  return symbol;
}

function reviewSummary(target: RegisteredReview, snapshot?: ReviewSnapshot) {
  if (!("selection" in target)) return "Draft · Checked locally";
  const kind = target.selection.kind;
  const title = { setup: "Setup", chart: "Chart", plan: "Saved plan", scenario: "Scenario" }[kind];
  if (!snapshot) return `${title} · Loading…`;
  if (snapshot.status !== "ready" || !snapshot.review_id) return `${title} · General chat ready`;
  const topics = new Set<string>();
  for (const { code } of snapshot.findings) {
    if (code.startsWith("setup_rules_")) topics.add("Rules");
    if (code === "setup_market_context") topics.add("Market");
    if (code === "planned_risk") topics.add("Risk");
    if (code === "scenario_branch") topics.add("Branches");
  }
  return [title, ...(topics.size ? topics : ["Verified findings"])].join(" · ");
}

function formatChatSummary(workspace: AgentWorkspace | undefined, prior: string, positions: boolean, statistics: boolean, level: number) {
  const memLabel = level === 2 ? "Behavioral memory on" : "Trade stats on";
  const items = [workspace?.symbol ? `Context: ${workspace.symbol}` : undefined, prior, positions && "Positions shared", statistics && memLabel].filter(Boolean);
  return items.join(" · ") || "General chat";
}

export function useAgentContext(
  target: RegisteredReview | undefined, snapshot: ReviewSnapshot | undefined,
  ticker: string | null, runtime: AgentStatus | undefined, messages: OrbitMessage[] = [], visible: NativeControl[] = [],
) {
  const [remember, setRemember] = useState(true);
  const [excluded, setExcluded] = useState(false);
  const validTicker = workspaceSymbol(ticker);
  const symbol = target ? undefined : validTicker;
  const workspace: AgentWorkspace | undefined = symbol && !excluded ? { symbol } : undefined;
  const isPubSetup = Boolean(target && "selection" in target && (target.selection.kind === "setup" || target.selection.kind === "chart"));
  const fallbackWorkspace: AgentWorkspace | undefined = isPubSetup && validTicker && !excluded ? { symbol: validTicker } : undefined;
  const provider = runtime?.credential === "configured" ? providerDisplay[runtime.settings.connection.provider].name : undefined;
  const positions = !target && !!runtime?.settings.share_positions;
  const level = runtime?.settings.memory_level ?? 0;
  const statistics = !target && level >= 1;
  const ready = snapshot?.status === "ready" && !!snapshot.review_id;
  const eligible = !!provider && (target ? ready && "selection" in target : !positions && !statistics);
  const includeHistory = eligible && remember;
  const history = includeHistory ? chatHistory(messages, workspace) : [];
  const prior = history.length ? `${history.length} prior ${history.length === 1 ? "exchange" : "exchanges"}` : "";
  const controls = agentControls(visible, target, snapshot);
  const summary = target ? [reviewSummary(target, snapshot), prior].filter(Boolean).join(" · ") : formatChatSummary(workspace, prior, positions, statistics, level);
  return {
    summary, controls: controls.length ? controls : undefined, eligible, includeHistory, history, setRemember,
    workspace, fallbackWorkspace, symbol, provider, positions, statistics, review: !!target, ready,
    local: !!target && !("selection" in target),
    includeTicker: () => setExcluded(false), excludeTicker: () => setExcluded(true),
  };
}
