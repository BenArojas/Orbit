import { useControlRegistry } from "./agent/useVisibleControls";
import { useCallback, useEffect, useRef, useState } from "react";
import { useShellShortcuts } from "./useShellShortcuts";
import { ShellHeader } from "./ShellHeader";
import { Outlet, useNavigate } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "@/lib/query";
import { Toaster } from "@/components/ui/Toaster";
import { useSettingsStore } from "@/store/settings";
import { usePaperBrokerStatus } from "@/hooks/usePaperBrokerConnection";
import { CommandPalette } from "./CommandPalette";
import { useAgentDockLayout } from "./agent/useAgentDockLayout";
import { clampDockWidth } from "./agent/domain/dockBentoMetrics";
import { useFoundationPreferences } from "./preferences";
import type { CoachingTrigger } from "./agent/useAgentCoaching";
import type { AgentPromptRequest } from "./agent/useAgentPromptDraft";
import type { RagCitationTarget } from "@/types/agentInlineCards";
import { citationRoute } from "./agent/domain/citationNavigation";
import { AgentDock } from "./AgentDock";
import { useAgentReviewWorkspace } from "./agent/useAgentReviewWorkspace";
import { DailyRoutineDrawer } from "./routine/DailyRoutineDrawer";
import { PaperWorkspaceNotice } from "./components/PaperWorkspaceNotice";
import { isLiveBrokerConnection } from "./live/useCachedAccountSnapshot";
import { useAccountStatus } from "./live/useAccountStatus";
import "./agentBridge";
import "./foundation.css";

export { destinations } from "./destinations";

function ShellWorkspace() {
  const navigate = useNavigate();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [routineOpen, setRoutineOpen] = useState(false);
  const [agentTicker, setAgentTicker] = useState<string | null>(null);
  const [coachingRequest, setCoachingRequest] = useState<{ id: number; trigger: CoachingTrigger } | null>(null);
  const [promptRequest, setPromptRequest] = useState<AgentPromptRequest | null>(null);
  const promptId = useRef(0);
  const agent = useAgentDockLayout();
  const review = useAgentReviewWorkspace(agent.openDock);
  const controls = useControlRegistry();
  const openAgentCoaching = useCallback((trigger: CoachingTrigger) => {
    agent.openDock();
    setCoachingRequest({ id: Date.now(), trigger });
  }, [agent]);
  function openAgentPrompt(prompt: string, options?: { replace?: boolean; ticker?: string | null }) {
    if (options?.ticker !== undefined) setAgentTicker(options.ticker);
    agent.openDock();
    setPromptRequest({ id: ++promptId.current, prompt, replace: options?.replace });
  }
  const theme = useSettingsStore((state) => state.themeMode);
  const storedDockWidth = useFoundationPreferences((state) => state.agentDockWidth);
  const dockWidth = clampDockWidth(storedDockWidth);
  const setTheme = useSettingsStore((state) => state.setThemeMode);
  const loadSettings = useSettingsStore((state) => state.loadSettings);
  const { sidecar, status: broker } = usePaperBrokerStatus();
  const brokerData = broker.isError ? undefined : broker.data;
  const accountSnapshot = useAccountStatus(brokerData);
  const brokerScope = brokerData?.connected
    ? brokerData.connection_id ?? `${brokerData.account_mode}:${brokerData.connected_port}`
    : brokerData && "disconnected";
  const isLive = isLiveBrokerConnection(broker.data);

  useEffect(() => { void loadSettings(); }, [loadSettings]);
  useShellShortcuts(theme, setTheme, setPaletteOpen);
  return <div className="plan-agent-shell" data-theme={theme}>
    <a className="skip-link" href="#workspace">Skip to workspace</a>
    <ShellHeader theme={theme} setTheme={setTheme} openPalette={() => setPaletteOpen(true)} agent={agent} isLive={isLive} routineOpen={routineOpen} onToggleRoutine={() => setRoutineOpen((open) => !open)} />
    <DailyRoutineDrawer open={routineOpen} onClose={() => setRoutineOpen(false)} onRunAgentBrief={(phase) => { setRoutineOpen(false); openAgentCoaching({ kind: "brief", phase }); }} />
    {isLive ? <div className="foundation-notice" data-mode="live">Live account</div>
      : <PaperWorkspaceNotice connection={brokerData} statusUnavailable={broker.isError || sidecar.status === "error"}
        snapshot={accountSnapshot.snapshot} snapshotIsLive={accountSnapshot.isLive}
        loading={accountSnapshot.loading} failed={accountSnapshot.failed} />}
    <div
      className="foundation-body"
      data-agent-docked={agent.open && !agent.overlay}
      style={{ "--agent-dock-width": `${dockWidth}px` } as React.CSSProperties}
    >
      <main id="workspace" tabIndex={-1}><Outlet context={{ setAgentTicker, openAgentCoaching, openAgentPrompt,
        registerControls: controls.registerControls, registerReview: review.registerReview, openReview: review.openReview }} /></main>
      <AgentDock visibleControls={controls.visible} open={agent.open} overlay={agent.overlay} pinned={agent.pinned} ticker={agentTicker} brokerScope={brokerScope}
        reviewTarget={review.current} reviewRun={review.run} onClearReview={review.clear}
        coachingRequest={coachingRequest} promptRequest={promptRequest} onClose={agent.close} onTogglePin={agent.togglePin} onRestoreFocus={agent.restoreFocus}
        onOpenCitation={(target: RagCitationTarget) => { navigate(citationRoute(target)); if (agent.overlay) agent.close(); }} />
    </div>
    <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
    <Toaster theme={theme} style={{
      "--normal-bg": "var(--card)", "--normal-text": "var(--ink)", "--normal-border": "var(--edge)",
    } as React.CSSProperties} />
  </div>;
}

export function PlanAgentShell() {
  return <QueryClientProvider client={queryClient}><ShellWorkspace /></QueryClientProvider>;
}
