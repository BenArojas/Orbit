import { useCallback } from "react";
import { useMutation } from "@tanstack/react-query";
import { useOutletContext } from "react-router-dom";
import { agentApi } from "@/services/agentApi";
import type { CritiqueResponse, DebriefResponse, ProviderSelection } from "@/types/agent";
import type { SessionBriefPhase, SessionBriefResponse } from "@/types/agentBrief";

export type CoachingTrigger =
  | { kind: "critique"; planId?: string; scenarioTreeId?: string }
  | { kind: "debrief"; date?: string }
  | { kind: "brief"; phase: SessionBriefPhase; date?: string };

export type CoachingResult =
  | { kind: "critique"; data: CritiqueResponse }
  | { kind: "debrief"; data: DebriefResponse }
  | { kind: "brief"; data: SessionBriefResponse };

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
      if (trigger.kind === "brief") {
        const data = await agentApi.brief({ phase: trigger.phase, date: trigger.date, include_ai: true, connection });
        return { kind: "brief", data };
      }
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
    if (trigger.kind === "brief" && trigger.phase === "close" && !brokerScope) return;
    mutate({ trigger, scope: brokerScope });
  }, [mutate, brokerScope]);
  const scopedKind = variables?.trigger.kind === "debrief" || (variables?.trigger.kind === "brief" && variables.trigger.phase === "close");
  const current = !scopedKind || variables?.scope === brokerScope;
  let error: string | null = null;
  if (current && mutation.isError) {
    error = variables?.trigger.kind === "critique"
      ? "Could not run Devil's Advocate check."
      : "Could not generate session brief.";
  }
  return { result: current ? mutation.data ?? null : null, error, pending: current && mutation.isPending, run, clear: reset };
}
