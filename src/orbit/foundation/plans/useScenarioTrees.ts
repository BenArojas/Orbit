import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { scenariosApi } from "@/services/scenariosApi";
import type { ScenarioBranchCreate, ScenarioTreeCreate, ScenarioTreeLiveStatus } from "@/types/scenarios";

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

export function useScenarioTreeWatch(treeId: string, active: boolean) {
  const [live, setLive] = useState<ScenarioTreeLiveStatus | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!active) {
      setLive(null);
      return;
    }
    const ctrl = new AbortController();
    setError(null);
    void (async () => {
      try {
        for await (const update of scenariosApi.watchStream(treeId, ctrl.signal)) {
          setLive(update);
        }
      } catch (err) {
        if (!ctrl.signal.aborted) setError(err);
      } finally {
        if (!ctrl.signal.aborted) setLive(null);
      }
    })();
    return () => {
      ctrl.abort();
      setLive(null);
    };
  }, [treeId, active]);

  const refresh = () => {
    void scenariosApi.status(treeId).then(setLive).catch(setError);
  };

  return { live, error, refresh };
}
