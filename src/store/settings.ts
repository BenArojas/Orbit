/**
 * Settings Store — App configuration persisted to SQLite
 *
 * Settings are loaded from SQLite on app start and written back on change.
 * The backend settings table (key-value store) is the source of truth.
 * This store is the in-memory mirror for the frontend.
 *
 * Backend API shape:
 *   GET  /settings         → { key: value, ... }   (plain object)
 *   PUT  /settings/{key}   → body { value: "..." }
 *
 * Orbit integration: Settings are per-module. When Parallax runs inside Orbit,
 * its settings keys are namespaced (e.g. "parallax.scan_interval").
 * MoonMarket has its own settings.
 */

import { create } from "zustand";
import { sidecarRequest } from "@/lib/sidecarClient";
import { queryClient } from "@/lib/query";

export type ThemeMode = "dark" | "light";

interface SettingsState {
  /** Scanner polling interval in seconds */
  scanInterval: number;

  /** Default timeframe for new charts */
  defaultTimeframe: string;

  /** Default candle period for history fetch */
  defaultPeriod: string;

  /** Global on/off toggle for native desktop notifications on trigger alerts */
  notificationsEnabled: boolean;

  /** Active color theme — swaps `.dark` / `.light` class on <html> */
  themeMode: ThemeMode;

  /** Whether settings have been loaded from backend */
  isLoaded: boolean;

  /** Actions */
  setScanInterval: (v: number) => void;
  setDefaultTimeframe: (v: string) => void;
  setDefaultPeriod: (v: string) => void;
  setNotificationsEnabled: (v: boolean) => void;
  setThemeMode: (v: ThemeMode) => void;

  /** Load all settings from backend SQLite */
  loadSettings: () => Promise<void>;

  /** Persist a single setting to backend */
  persistSetting: (key: string, value: string) => Promise<void>;
}

export const useSettingsStore = create<SettingsState>()((set, get) => ({
  scanInterval: 300,
  defaultTimeframe: "1D",
  defaultPeriod: "3M",
  notificationsEnabled: true,
  themeMode: "dark",
  isLoaded: false,

  setScanInterval: (v) => {
    set({ scanInterval: v });
    get().persistSetting("scan_interval", String(v));
  },

  setDefaultTimeframe: (v) => {
    set({ defaultTimeframe: v });
    get().persistSetting("default_timeframe", v);
  },

  setDefaultPeriod: (v) => {
    set({ defaultPeriod: v });
    get().persistSetting("default_period", v);
  },

  setNotificationsEnabled: (v) => {
    set({ notificationsEnabled: v });
    get().persistSetting("notifications_enabled", v ? "true" : "false");
  },

  setThemeMode: (v) => {
    set({ themeMode: v });
    get().persistSetting("theme_mode", v);
  },

  loadSettings: async () => {
    try {
      const settings = await queryClient.fetchQuery({
        queryKey: ["settings"],
        queryFn: () => sidecarRequest<Record<string, string>>("GET", "/settings"),
        staleTime: 0,
        // Packaged sidecar extraction can outlast the first settings request.
        retry: (failureCount, error) => error instanceof TypeError && failureCount < 120,
        retryDelay: 1000,
      });
      const rawTheme = settings["theme_mode"] ?? "dark";
      const themeMode: ThemeMode = rawTheme === "light" ? "light" : "dark";

      set({
        scanInterval: Number(settings["scan_interval"] ?? 300),
        defaultTimeframe: settings["default_timeframe"] ?? "1D",
        defaultPeriod: settings["default_period"] ?? "3M",
        notificationsEnabled: (settings["notifications_enabled"] ?? "true") === "true",
        themeMode,
        isLoaded: true,
      });
    } catch {
      // Backend not ready yet — use defaults
      console.warn("Settings: backend not available, using defaults");
      set({ isLoaded: true });
    }
  },

  persistSetting: async (key, value) => {
    try {
      await sidecarRequest("PUT", `/settings/${encodeURIComponent(key)}`, { value });
    } catch {
      console.warn("Settings: failed to persist a setting");
    }
  },
}));
