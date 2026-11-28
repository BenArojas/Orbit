import { useCallback, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { plansApi, type Draft, type Plan } from "./api";
import { PLANS_KEY } from "./planKeys";

const blank: Draft = { conid: 0, instrument: "option", entry: "", trigger: null, stop: null,
  targets: [], risk_budget: "500", horizon: "swing", entry_expires_at: null, playbook: null, watching: false };

export function usePlanDraft(plan: Plan | undefined, close: () => void) {
  const client = useQueryClient();
  const [draft, setDraft] = useState<Draft>({ ...blank, ...plan?.draft });
  const [settled, setSettled] = useState(draft);
  useEffect(() => { const timer = setTimeout(() => setSettled(draft), 300); return () => clearTimeout(timer); }, [draft]);
  const size = useQuery({ queryKey: ["plan-sizing", settled], queryFn: () => plansApi.size(settled),
    enabled: settled.conid > 0 && !!settled.entry && !!settled.risk_budget, retry: false, staleTime: 0 });
  const save = useMutation({
    mutationFn: () => plan ? plansApi.revise(plan, draft) : plansApi.create(draft),
    onSuccess: async () => { await client.invalidateQueries({ queryKey: PLANS_KEY }); close(); },
  });
  const resetSave = save.reset;
  const update = useCallback((change: Partial<Draft>) => {
    setDraft((value) => ({ ...value, ...change })); resetSave();
  }, [resetSave]);
  const sizingCurrent = settled === draft && size.isSuccess && !size.isFetching;
  return { draft, size, save, update, sizingCurrent };
}
