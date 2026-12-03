import { useEffect, type Dispatch, type SetStateAction } from "react";
import { useNavigate } from "react-router-dom";
import type { ThemeMode } from "@/store/settings";
import { sectionForPathname } from "./guide/guideSearch";

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

export function useShellShortcuts(theme: ThemeMode, setTheme: (mode: ThemeMode) => void, setPaletteOpen: Dispatch<SetStateAction<boolean>>) {
  const navigate = useNavigate();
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
      if (!event.metaKey && !event.ctrlKey && !event.altKey && event.key === "?" && !isEditableTarget(event.target)) {
        event.preventDefault();
        const section = sectionForPathname(window.location.pathname);
        navigate(section === "all" ? "/guide" : `/guide?section=${section}`);
      }
    };
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, [theme, setTheme, setPaletteOpen, navigate]);
}
