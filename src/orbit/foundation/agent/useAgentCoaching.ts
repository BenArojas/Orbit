import { useCallback } from "react";
import { useMutation } from "@tanstack/react-query";
import { useOutletContext } from "react-router-dom";
import { agentApi } from "@/services/agentApi";
import type { CritiqueResponse, DebriefResponse, ProviderSelection } from "@/types/agent";

export type CoachingTrigger =
  | { kind: "critique"; planId?: string; scenarioTreeId?: string }
  | { kind: "debrief"; date?: string };

export type CoachingResult =
  | { kind: "critique"; data: CritiqueResponse }
  | { kind: "debrief"; data: DebriefResponse };

export interface AgentShellOutletContext {
  setAgentTicker?: (ticker: string | null) => void;
  openAgentCoaching?: (trigger: CoachingTrigger) => void;
  openAgentPrompt?: (prompt: string, options?: { replace?: boolean; ticker?: string | null }) => void;
}

export function useAgentCoachingTrigger() {
  return useOutletContext<AgentShellOutletContext | undefined>()?.openAgentCoaching;
}

export function useAgentCoaching(brokerScope?: string, connection?: ProviderSelection) {
  const mutation = useMutation({
    mutationFn: async ({ trigger }: { trigger: CoachingTrigger; scope?: string }): Promise<CoachingResult> => {
      if (trigger.kind === "debrief") {
        const data = await agentApi.debrief({ date: trigger.date, include_ai: true, connection });
        return { kind: "debrief", data };
      }
      const data = await agentApi.critique({ plan_id: trigger.planId, scenario_tree_id: trigger.scenarioTreeId, connection });
      return { kind: "critique", data };
    },
  });
  const { mutate, variables, reset } = mutation;
  const run = useCallback((trigger: CoachingTrigger) => {
    if (trigger.kind === "debrief" && !brokerScope) return;
    mutate({ trigger, scope: brokerScope });
  }, [mutate, brokerScope]);
  const isDebrief = variables?.trigger.kind === "debrief";
  const current = !isDebrief || variables.scope === brokerScope;
  let error: string | null = null;
  if (current && mutation.isError) {
    error = isDebrief ? "Could not generate End-of-Day debrief." : "Could not run Devil's Advocate check.";
  }
  return { result: current ? mutation.data ?? null : null, error, pending: current && mutation.isPending, run, clear: reset };
}
