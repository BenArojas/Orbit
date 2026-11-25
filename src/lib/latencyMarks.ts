export function markSubmitAuthorized(planId: string): void {
  if (performance.getEntriesByName("orbit-latency-enabled").length) {
    performance.mark("orbit-submit-authorized", { detail: planId });
  }
}

export function markWatchPaint(sequence: number, callbackMs: number, available: boolean): void {
  performance.mark("orbit-watch-paint", { detail: { sequence, callbackMs, available } });
}
