import { useEffect, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { Button } from "@ui-sdk/react/button";
import { Toggle } from "@ui-sdk/react/toggle";
import { Moon, Search, Sun } from "lucide-react";
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "@/lib/query";
import { Toaster } from "@/components/ui/Toaster";
import { useSettingsStore } from "@/store/settings";
import { useFoundationPreferences } from "./preferences";
import { CommandPalette } from "./CommandPalette";
import { AgentDock } from "./AgentDock";
import "./agentBridge";
import "./foundation.css";

export const destinations = ["Ideas", "Plans", "Live", "Review", "Settings"] as const;

export function PlanAgentShell() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const theme = useSettingsStore((state) => state.themeMode);
  const setTheme = useSettingsStore((state) => state.setThemeMode);
  const loadSettings = useSettingsStore((state) => state.loadSettings);
  const { proDetails, set } = useFoundationPreferences();

  useEffect(() => { void loadSettings(); }, [loadSettings]);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    return () => { delete document.documentElement.dataset.theme; };
  }, [theme]);
  useEffect(() => {
    const keydown = (event: KeyboardEvent) => {
      if (!event.isTrusted || event.repeat || event.isComposing) return;
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault(); setPaletteOpen((open) => !open);
      }
      if ((event.metaKey || event.ctrlKey) && event.shiftKey && event.key.toLowerCase() === "d") {
        event.preventDefault(); setTheme(theme === "light" ? "dark" : "light");
      }
    };
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, [theme, setTheme]);

  return <QueryClientProvider client={queryClient}><div className="plan-agent-shell" data-theme={theme}>
    <a className="skip-link" href="#workspace">Skip to workspace</a>
    <header className="foundation-top">
      <a href="/ideas" className="orbit-wordmark"><i aria-hidden="true" />Orbit</a>
      <nav aria-label="Main navigation">
        {destinations.map((name) => <Button key={name} aria-label={name}
          aria-current={pathname === `/${name.toLowerCase()}` ? "page" : undefined}
          onClick={() => navigate(`/${name.toLowerCase()}`)}>{name}</Button>)}
      </nav>
      <div className="shell-tools">
        <span className="foundation-mode">Paper only</span>
        <Toggle aria-label="Pro details" pressed={proDetails} onPressedChange={(value) => set({ proDetails: value })}>Pro details</Toggle>
        <Button aria-label="Toggle theme" title="Toggle theme (⌘⇧D)" onClick={() => setTheme(theme === "light" ? "dark" : "light")}>
          {theme === "light" ? <Moon size={16} /> : <Sun size={16} />}
        </Button>
        <Button aria-label="Search commands" onClick={() => setPaletteOpen(true)}><Search size={15} /><span>Search</span><kbd>⌘K</kbd></Button>
      </div>
    </header>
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
