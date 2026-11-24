import { useLocation, useNavigate } from "react-router-dom";
import { Button } from "@ui-sdk/react/button";
import { Toggle } from "@ui-sdk/react/toggle";
import { Moon, Search, Sun } from "lucide-react";
import type { ThemeMode } from "@/store/settings";
import { useFoundationPreferences } from "./preferences";
import { destinations } from "./destinations";

export function ShellHeader({ theme, setTheme, openPalette }: { theme: ThemeMode; setTheme: (mode: ThemeMode) => void; openPalette: () => void }) {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { proDetails, set } = useFoundationPreferences();
  return <header className="foundation-top">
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
        <Button aria-label="Search commands" onClick={openPalette}><Search size={15} /><span>Search</span><kbd>⌘K</kbd></Button>
      </div>
    </header>;
}
