import { create } from "zustand";
import { persist } from "zustand/middleware";

export interface FoundationPreferencesState {
  proDetails: boolean;
  agentPinned: boolean;
  agentDockWidth: number;
  showLevel2Card: boolean;
  showExecutionStyle: boolean;
  enableShortSelling: boolean;
  enablePyramidAdds: boolean;
  showRawGreeks: boolean;
  showExtendedHours: boolean;
  showPortfolioRiskMatrix: boolean;
}

export type Preferences = FoundationPreferencesState & {
  set: (value: Partial<FoundationPreferencesState>) => void;
};

const DEFAULT_PREFS: FoundationPreferencesState = {
  proDetails: false,
  agentPinned: false,
  agentDockWidth: 460,
  showLevel2Card: false,
  showExecutionStyle: false,
  enableShortSelling: false,
  enablePyramidAdds: false,
  showRawGreeks: false,
  showExtendedHours: false,
  showPortfolioRiskMatrix: false,
};

export const useFoundationPreferences = create<Preferences>()(persist(
  (set) => ({
    ...DEFAULT_PREFS,
    set,
  }),
  {
    name: "orbit.ui-preferences",
    partialize: (state) => ({
      proDetails: state.proDetails,
      agentPinned: state.agentPinned,
      agentDockWidth: state.agentDockWidth,
      showLevel2Card: state.showLevel2Card,
      showExecutionStyle: state.showExecutionStyle,
      enableShortSelling: state.enableShortSelling,
      enablePyramidAdds: state.enablePyramidAdds,
      showRawGreeks: state.showRawGreeks,
      showExtendedHours: state.showExtendedHours,
      showPortfolioRiskMatrix: state.showPortfolioRiskMatrix,
    }),
  },
));
