import { useEffect, useState } from "react";
import { useShellShortcuts } from "./useShellShortcuts";
import { ShellHeader } from "./ShellHeader";
import { Outlet } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "@/lib/query";
import { Toaster } from "@/components/ui/Toaster";
import { useSettingsStore } from "@/store/settings";
import { CommandPalette } from "./CommandPalette";
import { AgentDock } from "./AgentDock";
import "./agentBridge";
import "./foundation.css";

export { destinations } from "./destinations";

export function PlanAgentShell() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const theme = useSettingsStore((state) => state.themeMode);
  const setTheme = useSettingsStore((state) => state.setThemeMode);
  const loadSettings = useSettingsStore((state) => state.loadSettings);

  useEffect(() => { void loadSettings(); }, [loadSettings]);
  useShellShortcuts(theme, setTheme, setPaletteOpen);
  return <QueryClientProvider client={queryClient}><div className="plan-agent-shell" data-theme={theme}>
    <a className="skip-link" href="#workspace">Skip to workspace</a>
    <ShellHeader theme={theme} setTheme={setTheme} openPalette={() => setPaletteOpen(true)} />
    <div className="foundation-notice">Paper workspace <span>Plans and Live connect only to your verified paper account. Live trading remains disabled until Phase 10 approval.</span></div>
    <div className="foundation-body">
      <main id="workspace" tabIndex={-1}><Outlet /></main>
      <AgentDock />
    </div>
    <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
    <Toaster theme={theme} style={{
      "--normal-bg": "var(--card)", "--normal-text": "var(--ink)", "--normal-border": "var(--edge)",
    } as React.CSSProperties} />
  </div></QueryClientProvider>;
}
