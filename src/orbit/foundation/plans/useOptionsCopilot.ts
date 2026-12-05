import { useMutation, useQuery } from "@tanstack/react-query";
import { optionsApi } from "@/services/optionsApi";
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
