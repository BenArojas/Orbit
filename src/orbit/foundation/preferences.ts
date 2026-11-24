import { create } from "zustand";
import { persist } from "zustand/middleware";

type Preferences = {
  proDetails: boolean;
  set: (value: Partial<Pick<Preferences, "proDetails">>) => void;
};

export const useFoundationPreferences = create<Preferences>()(persist(
  (set) => ({
    proDetails: false,
    set,
  }),
  { name: "orbit.ui-preferences", partialize: ({ proDetails }) => ({ proDetails }) },
));
