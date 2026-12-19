import { useLayoutEffect } from "react";
import type { PrepareChartAlert, RegisterChartAlert } from "@/types/chartAlertPreparation";
import type { AgentAlertProposal } from "@/types/agentReview";

export function useChartAlertPreparation(register: RegisterChartAlert | undefined, conid: number,
  available: boolean, fill: (proposal: AgentAlertProposal) => void) {
  useLayoutEffect(() => {
    if (!register || !available) return;
    let active = true;
    const prepare: PrepareChartAlert = proposal => {
      if (!active || proposal.conid !== conid || !Number.isFinite(proposal.price) || proposal.price < 1e-8) return false;
      if (proposal.direction !== "crosses_above" && proposal.direction !== "crosses_below") return false;
      active = false;
      fill(proposal);
      return true;
    };
    register(() => prepare);
    return () => {
      active = false;
      register(undefined);
    };
  }, [register, conid, available, fill]);
}
