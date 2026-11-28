import { create } from "zustand";
import { persist } from "zustand/middleware";

type Preferences = {
  proDetails: boolean;
  agentPinned: boolean;
  set: (value: Partial<Pick<Preferences, "proDetails" | "agentPinned">>) => void;
};

export const useFoundationPreferences = create<Preferences>()(persist(
  (set) => ({
    proDetails: false,
    agentPinned: false,
    set,
  }),
  { name: "orbit.ui-preferences", partialize: ({ proDetails, agentPinned }) => ({ proDetails, agentPinned }) },
));
