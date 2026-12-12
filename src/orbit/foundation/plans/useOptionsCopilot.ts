import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { optionsApi } from "@/services/optionsApi";
import type { OptionComparisonRequest, OptionComparisonResult, OptionSelection, OptionThesis } from "@/types/optionComparison";
import { plansApi, type Plan } from "./api";
import { PLANS_KEY } from "./planKeys";
import type { OptionIntentRequest } from "@/types/optionsCopilot";

export function useOptionsCopilotProposal() {
  return useMutation({
    mutationFn: (request: OptionIntentRequest) => optionsApi.proposeIntent(request),
  });
}

export function useMiniOptionChain(underlyingConid: number | undefined, expiration: string, strikesAroundAtm = 5) {
  return useQuery({
    queryKey: ["mini-option-chain", underlyingConid, expiration, strikesAroundAtm],
    queryFn: ({ signal }) => optionsApi.miniChain(underlyingConid!, expiration, strikesAroundAtm, signal),
    enabled: !!underlyingConid && !!expiration,
    retry: false,
  });
}

interface ComparisonView {
  request: OptionComparisonRequest;
  result: OptionComparisonResult;
}

function signature(thesis: OptionThesis | null) {
  return thesis ? JSON.stringify(thesis) : "";
}

function assertReview(result: OptionComparisonResult) {
  if (!result.draft || !result.contracts[0] || !result.valid_until || Date.parse(result.valid_until) <= Date.now()) {
    throw new Error(result.reason ?? "The live quotes expired during the recheck. Review the contract again.");
  }
  return result.draft;
}

function useOptionContractReview(current: () => string, onCreated?: (plan: Plan) => void) {
  const query = useQueryClient();
  const [view, setView] = useState<ComparisonView | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const review = useMutation({
    mutationFn: async (request: OptionComparisonRequest) => {
      const result = await optionsApi.compareOptions(request);
      assertReview(result);
      return { request, result };
    },
    onSuccess: (checked) => {
      if (signature(checked.request.thesis) === current()) setView(checked);
    },
  });
  const stage = useMutation({
    mutationFn: async (checked: ComparisonView) => {
      const result = await optionsApi.compareOptions(checked.request);
      if (signature(checked.request.thesis) !== current()) throw new Error("Comparison inputs changed. Compare again before staging.");
      const draft = assertReview(result);
      if (Number(draft.entry) !== Number(checked.result.draft?.entry)) {
        setView({ request: checked.request, result });
        setNotice("The checked debit changed. Review the updated price and confirm again.");
        return null;
      }
      return plansApi.create(draft);
    },
    onSuccess: (created) => {
      if (!created) return;
      void query.invalidateQueries({ queryKey: PLANS_KEY });
      onCreated?.(created);
    },
  });
  return { view, setView, notice, setNotice, review, stage };
}

export function useOptionComparison(onCreated?: (plan: Plan) => void) {
  const [input, setInput] = useState<OptionThesis | null>(null);
  const current = useRef("");
  useEffect(() => () => { current.current = ""; }, []);
  const compare = useMutation({
    mutationFn: async (request: OptionComparisonRequest) => ({ request, result: await optionsApi.compareOptions(request) }),
  });
  const selection = useOptionContractReview(() => current.current, onCreated);
  const changed = !!compare.data && signature(compare.data.request.thesis) !== signature(input);

  function update(thesis: OptionThesis | null) {
    current.current = signature(thesis);
    setInput(thesis);
    selection.setView(null);
    selection.setNotice(null);
  }

  function submit(thesis: OptionThesis) {
    update(thesis);
    compare.mutate({ thesis });
  }

  function review(choice: OptionSelection) {
    if (!input || changed) return;
    selection.setView(null);
    selection.setNotice(null);
    selection.review.mutate({ thesis: input, selection: choice });
  }

  return { compare, changed, update, submit, review, selection };
}
