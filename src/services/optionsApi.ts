import { sidecarRequest } from "@/lib/sidecarClient";
import type { OptionChain, OptionExpirations, OptionPair } from "@/types/optionPicker";

const base = "/data/options";
export const optionsApi = {
  expirations: (id: number, symbol: string, signal?: AbortSignal) =>
    sidecarRequest<OptionExpirations>("GET", `${base}/expirations/${id}?${new URLSearchParams({ symbol })}`, undefined, signal),
  chain: (id: number, expiration: string, signal?: AbortSignal) =>
    sidecarRequest<OptionChain>("GET", `${base}/chain/${id}?${new URLSearchParams({ expiration })}`, undefined, signal),
  contract: (id: number, expiration: string, strike: number, signal?: AbortSignal) =>
    sidecarRequest<OptionPair>("GET", `${base}/contract/${id}?${new URLSearchParams({ expiration, strike: String(strike) })}`, undefined, signal),
};
