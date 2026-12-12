import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { scenariosApi } from "@/services/scenariosApi";
import type { ScenarioBranchCreate, ScenarioTreeCreate, ScenarioTreeLiveStatus } from "@/types/scenarios";
import { ideasApi } from "../ideas/api";
import { plansApi, type Plan } from "./api";

export const SCENARIOS_KEY = ["engine", "scenarios"] as const;

export function useScenarioTrees() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: SCENARIOS_KEY, queryFn: scenariosApi.list, retry: false });
  const create = useMutation({
    mutationFn: (body: ScenarioTreeCreate) => scenariosApi.create(body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: SCENARIOS_KEY }),
  });
  const addBranch = useMutation({
    mutationFn: ({ treeId, branch }: { treeId: string; branch: ScenarioBranchCreate }) =>
      scenariosApi.addBranch(treeId, branch),
    onSuccess: () => void qc.invalidateQueries({ queryKey: SCENARIOS_KEY }),
  });
  const remove = useMutation({
    mutationFn: (treeId: string) => scenariosApi.remove(treeId),
    onSuccess: () => void qc.invalidateQueries({ queryKey: SCENARIOS_KEY }),
  });
  return { list, create, addBranch, remove };
}

export function useScenarioSymbols(primary: Plan | undefined, known: string) {
  const pool = useQuery({ queryKey: ["ideas", "candidates"], queryFn: ideasApi.candidates,
    enabled: !known, staleTime: 60_000, retry: false });
  const symbols = new Map(pool.data?.items.map(item => [item.conid, item.symbol]));
  const cached = primary && symbols.get(primary.draft.conid);
  const sizing = useQuery({ queryKey: ["plan-sizing", primary?.draft], queryFn: () => plansApi.size(primary!.draft),
    enabled: primary?.draft.instrument === "stock" && !known && !cached, retry: false });
  return { symbols, symbol: known || cached || sizing.data?.symbol || "", sizing };
}

function useScenarioSnapshot(treeId: string) {
  const [live, setLive] = useState<ScenarioTreeLiveStatus | null>(null);
  const [error, setError] = useState<unknown>(null);
  const request = useRef<AbortController | null>(null);
  const reset = useCallback((failure: unknown = null) => {
    request.current?.abort();
    setLive(null);
    setError(failure);
  }, []);
  const receive = useCallback((update: ScenarioTreeLiveStatus) => {
    if (update.tree_id !== treeId) return;
    request.current?.abort();
    setError(null);
    setLive(update);
  }, [treeId]);
  const refresh = () => {
    reset();
    const ctrl = new AbortController();
    request.current = ctrl;
    void scenariosApi.status(treeId, ctrl.signal).then(update => {
      if (!ctrl.signal.aborted) receive(update);
    }).catch(err => { if (!ctrl.signal.aborted) reset(err); });
  };
  useEffect(() => {
    if (!live?.valid_until) return;
    const timeout = Date.parse(live.valid_until) - Date.now();
    const id = window.setTimeout(() => reset(new Error("Quote expired. Waiting for a fresh price.")), Math.max(0, timeout));
    return () => window.clearTimeout(id);
  }, [live, reset]);
  const usable = live?.valid_until && Date.parse(live.valid_until) > Date.now() &&
    ["live", "delayed"].includes(live.market_data_type) && live.underlying_price != null;
  return { live: usable ? live : null, unavailable: !!live && !usable, error, reset, receive, refresh };
}

export function useScenarioTreeWatch(treeId: string, active: boolean) {
  const { receive, reset, ...snapshot } = useScenarioSnapshot(treeId);

  useEffect(() => {
    reset();
    if (!active) return () => reset();
    const ctrl = new AbortController();
    void (async () => {
      try {
        for await (const update of scenariosApi.watchStream(treeId, ctrl.signal)) {
          if (ctrl.signal.aborted) return;
          receive(update);
        }
        if (!ctrl.signal.aborted) reset(new Error("Quote stream ended. Restart watching to reconnect."));
      } catch (err) {
        if (!ctrl.signal.aborted) reset(err);
      }
    })();
    return () => {
      ctrl.abort();
      reset();
    };
  }, [treeId, active, receive, reset]);

  return snapshot;
}
