import { create } from "zustand";
import { persist } from "zustand/middleware";
import { tradingDateKey } from "./routineModel";

interface DailyRoutineState {
  dateKey: string;
  completedIds: string[];
  toggleStep: (stepId: string) => void;
  resetIfNewDay: () => void;
}

export const useDailyRoutine = create<DailyRoutineState>()(
  persist(
    (set, get) => ({
      dateKey: tradingDateKey(),
      completedIds: [],
      resetIfNewDay: () => {
        const today = tradingDateKey();
        if (get().dateKey !== today) {
          set({ dateKey: today, completedIds: [] });
        }
      },
      toggleStep: (stepId: string) => {
        const today = tradingDateKey();
        const current = get().dateKey === today ? get().completedIds : [];
        const next = current.includes(stepId)
          ? current.filter((id) => id !== stepId)
          : [...current, stepId];
        set({ dateKey: today, completedIds: next });
      },
    }),
    { name: "orbit.daily-routine" },
  ),
);
