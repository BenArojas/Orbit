import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/sidecarClient";
import type { WatchUpdate } from "@/types/planWatch";
import { plansApi, type Plan } from "./api";

type State = "connecting" | "streaming" | "unavailable" | "snapshot";
type Display = { key: string; state: State; update?: WatchUpdate };

export function useWatchPrice({ id, revision }: Plan) {
  const key = `${id}:${revision}`;
  const [display, setDisplay] = useState<Display>();
  const [refreshVersion, bumpRefresh] = useState(0);
  const refreshKey = useRef<string | undefined>(undefined);
  const [visible, setVisible] = useState(() => !document.hidden);
  useEffect(() => {
    const change = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", change);
    return () => document.removeEventListener("visibilitychange", change);
  }, []);
  useEffect(() => {
    if (!visible) return;
    const manual = refreshKey.current === key;
    refreshKey.current = undefined;
    return connectWatch({ id, revision }, key, manual, setDisplay);
  }, [id, revision, key, refreshVersion, visible]);
  const current = visible && display?.key === key ? display : undefined;
  return { snapshot: current?.update?.snapshot, timing: current?.update?.timing,
    state: current?.state ?? "connecting", refresh: () => { refreshKey.current = key; bumpRefresh((n) => n + 1); } };
}

function connectWatch(plan: Pick<Plan, "id" | "revision">, key: string, manual: boolean,
  publish: (display: Display) => void) {
  const controller = new AbortController();
  let retry: ReturnType<typeof setTimeout>, expiry: ReturnType<typeof setTimeout>;
  const snapshotAbort = manual ? new AbortController() : undefined;
  let awaitingManual = manual;
  const show = (state: State, update?: WatchUpdate) => {
    if (controller.signal.aborted) return;
    clearTimeout(expiry);
    publish({ key, state, update });
    const age = update?.snapshot.quote.age_seconds;
    if (update?.snapshot.status !== "unavailable" && age != null) {
      expiry = setTimeout(() => show("unavailable"), Math.max(0, 5000 - age * 1000));
    }
  };
  const listen = async () => {
    let retryable = true;
    try {
      for await (const update of plansApi.watchUpdates(plan, controller.signal)) {
        if (update.snapshot.revision !== plan.revision) break;
        awaitingManual = false;
        snapshotAbort?.abort();
        show("streaming", update);
      }
    } catch (error) {
      retryable = !(error instanceof ApiError && [401, 403, 404, 409].includes(error.status));
    }
    if (controller.signal.aborted) return;
    if (!awaitingManual) show("unavailable");
    if (retryable) retry = setTimeout(() => void listen(), 2000);
  };
  show("connecting");
  if (snapshotAbort) void manualSnapshot(plan, snapshotAbort.signal, show);
  void listen();
  return () => {
    controller.abort();
    snapshotAbort?.abort();
    clearTimeout(retry);
    clearTimeout(expiry);
  };
}

async function manualSnapshot(plan: Pick<Plan, "id" | "revision">, signal: AbortSignal,
  show: (state: State, update?: WatchUpdate) => void) {
  try {
    const snapshot = await plansApi.watchStatus(plan, signal);
    if (!signal.aborted && snapshot.revision === plan.revision) show("snapshot", { snapshot });
  } catch {
    if (!signal.aborted) show("unavailable");
  }
}
