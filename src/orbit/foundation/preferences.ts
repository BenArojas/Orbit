import { create } from "zustand";
import { persist } from "zustand/middleware";

type Preferences = {
  proDetails: boolean;
  sharePositions: boolean;
  set: (value: Partial<Pick<Preferences, "proDetails" | "sharePositions">>) => void;
};

export const useFoundationPreferences = create<Preferences>()(persist(
  (set) => ({
    proDetails: false,
    sharePositions: false,
    set,
  }),
  { name: "orbit.ui-preferences", partialize: ({ proDetails, sharePositions }) => ({ proDetails, sharePositions }) },
));
