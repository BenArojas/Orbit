import { useCallback, useState } from "react";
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
}

export function useAgentCoachingTrigger() {
  return useOutletContext<AgentShellOutletContext | undefined>()?.openAgentCoaching;
}

export function useAgentCoaching(connection?: ProviderSelection) {
  const [result, setResult] = useState<CoachingResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const critique = useMutation({
    mutationFn: (vars: { planId?: string; scenarioTreeId?: string }) =>
      agentApi.critique({ plan_id: vars.planId, scenario_tree_id: vars.scenarioTreeId, connection }),
    onSuccess: (data) => { setError(null); setResult({ kind: "critique", data }); },
    onError: () => setError("Could not run Devil's Advocate check."),
  });
  const debrief = useMutation({
    mutationFn: (vars?: { date?: string }) =>
      agentApi.debrief({ date: vars?.date, include_ai: true, connection }),
    onSuccess: (data) => { setError(null); setResult({ kind: "debrief", data }); },
    onError: () => setError("Could not generate End-of-Day debrief."),
  });
  const run = useCallback((trigger: CoachingTrigger) => {
    setError(null);
    if (trigger.kind === "critique") critique.mutate({ planId: trigger.planId, scenarioTreeId: trigger.scenarioTreeId });
    else debrief.mutate({ date: trigger.date });
  }, [critique, debrief]);
  const clear = useCallback(() => { setResult(null); setError(null); }, []);
  return { result, error, pending: critique.isPending || debrief.isPending, run, clear };
}
