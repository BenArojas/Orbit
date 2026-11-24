import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { plansApi, type Plan } from "./api";
import { PLANS_KEY } from "./planKeys";

export function useSharedRisk(plans: Plan[]) {
  const client = useQueryClient();
  const [selected, setSelected] = useState<string[]>([]);
  const [budget, setBudget] = useState("500");
  const [settled, setSettled] = useState(budget);
  const [review, setReview] = useState("");
  useEffect(() => { const timer = setTimeout(() => setSettled(budget), 300); return () => clearTimeout(timer); }, [budget]);
  const request = { plans: plans.filter((plan) => selected.includes(plan.id)).map((plan) => ({ plan_id: plan.id, revision: plan.revision })), risk_budget: settled };
  const signature = JSON.stringify(request);
  const preview = useQuery({ queryKey: ["shared-risk", request], queryFn: () => plansApi.riskPreview(request),
    enabled: request.plans.length > 0 && !!settled, retry: false });
  const accept = useMutation({ mutationFn: () => plansApi.acceptRisk(request),
    onSuccess: async () => { await client.invalidateQueries({ queryKey: PLANS_KEY }); setSelected([]); setReview(""); } });
  const current = budget === settled && preview.isSuccess && !preview.isFetching;
  const reset = () => { setReview(""); accept.reset(); };
  return { selected, setSelected, budget, setBudget, review, setReview, signature, preview, accept, current, reset };
}
