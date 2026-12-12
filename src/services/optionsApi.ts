import { sidecarRequest } from "@/lib/sidecarClient";
import type { OptionChain, OptionExpirations, OptionPair } from "@/types/optionPicker";
import type { MiniOptionChainResponse, OptionIntentRequest, OptionIntentResponse } from "@/types/optionsCopilot";
import type { OptionComparisonLevels, OptionComparisonRequest, OptionComparisonResult } from "@/types/optionComparison";

const base = "/data/options";
export const optionsApi = {
  expirations: (id: number, symbol: string, signal?: AbortSignal) =>
    sidecarRequest<OptionExpirations>("GET", `${base}/expirations/${id}?${new URLSearchParams({ symbol })}`, undefined, signal),
  chain: (id: number, expiration: string, signal?: AbortSignal) =>
    sidecarRequest<OptionChain>("GET", `${base}/chain/${id}?${new URLSearchParams({ expiration })}`, undefined, signal),
  contract: (id: number, expiration: string, strike: number, signal?: AbortSignal) =>
    sidecarRequest<OptionPair>("GET", `${base}/contract/${id}?${new URLSearchParams({ expiration, strike: String(strike) })}`, undefined, signal),
  miniChain: (id: number, expiration: string, strikesAroundAtm = 5, signal?: AbortSignal) =>
    sidecarRequest<MiniOptionChainResponse>(
      "GET",
      `${base}/mini-chain/${id}?${new URLSearchParams({ expiration, strikes_around_atm: String(strikesAroundAtm) })}`,
      undefined,
      signal,
    ),
  proposeIntent: (request: OptionIntentRequest) =>
    sidecarRequest<OptionIntentResponse>("POST", `${base}/copilot/propose`, request),
  compareOptions: (request: OptionComparisonRequest) =>
    sidecarRequest<OptionComparisonResult>("POST", `${base}/copilot/compare`, request),
  comparisonLevels: (symbol: string, signal?: AbortSignal) =>
    sidecarRequest<OptionComparisonLevels>("GET", `${base}/copilot/levels?${new URLSearchParams({ symbol })}`, undefined, signal),
};
