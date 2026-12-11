import { useState } from "react";
import { useNavigate, useOutletContext, useSearchParams } from "react-router-dom";
import { create } from "zustand";
import { persist } from "zustand/middleware";
import { isVerifiedPaperConnection, usePaperBrokerStatus } from "@/hooks/usePaperBrokerConnection";
import type { Plan } from "../plans/api";
import type { Candidate } from "../ideas/api";
import { useAgentRuntime } from "../agent/useAgentRuntime";
import type { AgentShellOutletContext } from "../agent/useAgentCoaching";

type Stage = "new" | "explore" | "done";
const useFirstRunState = create<{ stage: Stage; setStage: (stage: Stage) => void }>()(persist(
  (set) => ({ stage: "new", setStage: (stage) => set({ stage }) }),
  { name: "orbit.first-run" },
));

export function useGettingStarted() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { openAgentPrompt } = useOutletContext<AgentShellOutletContext | undefined>() ?? {};
  const [demo, setDemo] = useState(false);
  const [paperDraft, setPaperDraft] = useState<number | null>(null);
  const { stage, setStage } = useFirstRunState();
  const runtime = useAgentRuntime();
  const { status } = usePaperBrokerStatus();
  const broker = status.isError ? undefined : status.data;
  const paper = isVerifiedPaperConnection(broker);
  const requested = params.get("gettingStarted") === "1";
  const exploring = stage === "explore";
  function changeStage(next: "explore" | "done") {
    setStage(next);
    setDemo(false);
    setPaperDraft(null);
    if (requested) setParams((current) => { current.delete("gettingStarted"); return current; }, { replace: true });
  }
  function askAboutSetup(candidate: Candidate, evidence?: string) {
    const context = evidence ? ` Orbit’s Matching tickers scan shows: ${evidence.slice(0, 1500)}` : "";
    openAgentPrompt?.(
      `Let’s review ${candidate.symbol}.${context} Explain what passes, what is missing or failing, and whether it’s worth watching or drafting a plan—and if so, ask me for my entry, stop, target, and dollar risk budget.`,
      { replace: true, ticker: candidate.symbol },
    );
  }
  return {
    requested, demo, setDemo, paper, runtime, exploring, paperDraft,
    invite: stage === "new" && runtime.data?.credential === "missing",
    begin: () => setParams((current) => { current.set("gettingStarted", "1"); return current; }),
    explore: () => changeStage("explore"), dismiss: () => changeStage("done"),
    prepare: (candidate: Candidate) => { if (paper) setPaperDraft(candidate.conid); },
    closeDraft: () => setPaperDraft(null),
    review: (plan: Plan) => { changeStage("done"); navigate(`/plans?review=${encodeURIComponent(plan.id)}`); },
    askAboutSetup,
    askAboutScan: () => openAgentPrompt?.("Guide me through finding a setup for a paper trade in Orbit. Ask which ticker or watchlist I want to inspect, and help me understand which scan evidence to check before drafting a plan."),
  };
}
