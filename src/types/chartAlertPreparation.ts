import type { Dispatch, SetStateAction } from "react";
import type { AgentAlertProposal } from "./agentReview";

export type PrepareChartAlert = (proposal: AgentAlertProposal) => boolean;
export type RegisterChartAlert = Dispatch<SetStateAction<PrepareChartAlert | undefined>>;
