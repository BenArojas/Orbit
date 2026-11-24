import { useEffect, type Dispatch, type SetStateAction } from "react";
import type { ThemeMode } from "@/store/settings";

export function useShellShortcuts(theme: ThemeMode, setTheme: (mode: ThemeMode) => void, setPaletteOpen: Dispatch<SetStateAction<boolean>>) {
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

}
