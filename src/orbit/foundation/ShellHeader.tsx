import { useLocation, useNavigate } from "react-router-dom";
import { Button } from "@ui-sdk/react/button";
import { BookOpen, CheckSquare, MessageSquare, Moon, Search, Sun } from "lucide-react";
import type { ThemeMode } from "@/store/settings";
import type { useAgentDockLayout } from "./agent/useAgentDockLayout";
import { destinations } from "./destinations";
import { sectionForPathname } from "./guide/guideSearch";

export function ShellHeader({ theme, setTheme, openPalette, agent, isLive, routineOpen, onToggleRoutine }: { theme: ThemeMode; setTheme: (mode: ThemeMode) => void; openPalette: () => void; agent: Pick<ReturnType<typeof useAgentDockLayout>, "open" | "toggle" | "trigger">; isLive: boolean; routineOpen?: boolean; onToggleRoutine?: () => void }) {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  return <header className="foundation-top">
      <a href="/ideas" className="orbit-wordmark"><i aria-hidden="true" />Orbit</a>
      <nav aria-label="Main navigation">
        {destinations.map((name) => <Button key={name} aria-label={name}
          aria-current={pathname === `/${name.toLowerCase()}` ? "page" : undefined}
          onClick={() => navigate(`/${name.toLowerCase()}`)}>{name}</Button>)}
      </nav>
      <div className="shell-tools">
        <span className="foundation-mode" data-mode={isLive ? "live" : "paper"}>{isLive ? "Live account" : "Paper"}</span>
        <Button aria-label="Toggle theme" title="Toggle theme (⌘⇧D)" onClick={() => setTheme(theme === "light" ? "dark" : "light")}>
          {theme === "light" ? <Moon size={16} /> : <Sun size={16} />}
        </Button>
        {onToggleRoutine && (
          <Button className="routine-trigger" aria-label="Today's Routine" aria-expanded={Boolean(routineOpen)} onClick={onToggleRoutine}>
            <CheckSquare size={16} aria-hidden="true" /><span>Routine</span>
          </Button>
        )}
        <Button className="guide-trigger" aria-label="Open Feature Guide" title="Feature Guide (?)"
          aria-current={pathname === "/guide" ? "page" : undefined}
          onClick={() => {
            const section = sectionForPathname(pathname);
            navigate(section === "all" ? "/guide" : `/guide?section=${section}`);
          }}><BookOpen size={16} aria-hidden="true" /><span>Guide</span></Button>
        <Button ref={agent.trigger} className="agent-trigger" aria-label={agent.open ? "Hide Orbit Agent" : "Open Orbit Agent"}
          aria-expanded={agent.open} aria-controls="orbit-agent-panel" onClick={agent.toggle}><MessageSquare size={16} aria-hidden="true" /><span>Agent</span></Button>
        <Button aria-label="Search commands" onClick={openPalette}><Search size={15} /><span>Search</span><kbd>⌘K</kbd></Button>
      </div>
    </header>;
}
