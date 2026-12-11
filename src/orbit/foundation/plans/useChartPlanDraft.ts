import { useCallback, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CHART_PLAN_DRAFTS_KEY, chartPlanDrafts } from "@/services/chartPlanDrafts";
import type { ChartPlanDraft, ChartPlanDraftFields, ChartPlanInstrument, ChartPlanSizeRequest } from "@/types/chartPlanDraft";
import { planError, type Plan } from "./api";
import { reviseStockPlan, stockPlanFields } from "./stockPlanRevision";
import { PLANS_KEY } from "./planKeys";

function initialFields({ conid, symbol }: ChartPlanInstrument): ChartPlanDraftFields {
  return { conid, symbol, entry: "", stop: "", targets: [""], riskBudget: "500", trigger: "",
    horizon: "swing", playbook: null, watching: false, entryExpiresAt: null, direction: "long", executionStyle: "standard" };
}

function useDraftSizing({ conid, entry, stop, riskBudget, direction = "long" }: ChartPlanDraftFields) {
  const [settled, setSettled] = useState<ChartPlanSizeRequest>({ conid, entry, stop, riskBudget, direction });
  useEffect(() => {
    const timer = setTimeout(() => setSettled({ conid, entry, stop, riskBudget, direction }), 250);
    return () => clearTimeout(timer);
  }, [conid, entry, stop, riskBudget, direction]);

  const complete = [entry, stop, riskBudget].every((value) => validDraftPrice(value) && Number(value) > 0);
  const current = settled.conid === conid && settled.entry === entry && settled.stop === stop
    && settled.riskBudget === riskBudget && (settled.direction ?? "long") === direction;
  const ordered = direction === "short" ? Number(stop) > Number(entry) : Number(stop) < Number(entry);
  const size = useQuery({
    queryKey: ["chart-plan-draft-sizing", settled],
    queryFn: ({ signal }) => chartPlanDrafts.size(settled, signal),
    enabled: complete && ordered && current,
    retry: false,
  });
  if (!complete) return { message: "Enter an entry, stop, and risk budget to calculate size." };
  if (!ordered) return { message: direction === "short" ? "The stop must be above the entry for a short plan." : "The stop must be below the entry." };
  if (!current || size.isFetching || size.isPending) return { message: "Calculating size…" };
  if (size.error) return { message: size.error.message, error: true, retry: () => void size.refetch() };
  return { size: size.data };
}

export function validDraftPrice(value: string) {
  return /^(?:\d+(?:\.\d*)?|\.\d+)$/.test(value.trim());
}

export function useChartPlanDraft(instrument: ChartPlanInstrument, initialDraft?: ChartPlanDraft, existingPlan?: Plan, onRevised?: (plan: Plan) => void, paperOnly = false) {
  const client = useQueryClient();
  const [id] = useState(() => initialDraft?.id ?? crypto.randomUUID());
  const [revision, setRevision] = useState(initialDraft?.revision ?? null);
  const [fields, setFields] = useState(() => {
    if (existingPlan) return stockPlanFields(existingPlan, instrument);
    if (initialDraft) return initialDraft.fields;
    return { ...initialFields(instrument), ...(paperOnly && { paperOnly: true }) };
  });
  const [reason, setReason] = useState(initialDraft?.reason ?? null);
  const sizing = useDraftSizing(fields);
  const save = useMutation({
    mutationFn: async () => {
      if (!existingPlan) return chartPlanDrafts.save(id, { basedOn: revision, fields });
      try { return { status: "verified" as const, plan: await reviseStockPlan(existingPlan, fields) }; }
      catch (error) { throw new Error(planError(error)); }
    },
    onSuccess: async (result) => {
      if (result.status === "working") {
        setRevision(result.draft.revision);
        setReason(result.reason);
      }
      void client.invalidateQueries({ queryKey: CHART_PLAN_DRAFTS_KEY });
      if (result.status === "verified") {
        await client.invalidateQueries({ queryKey: PLANS_KEY });
        if (existingPlan) onRevised?.(result.plan);
      }
    },
  });
  const resetSave = save.reset;

  const update = useCallback((change: Partial<ChartPlanDraftFields>) => {
    setFields((current) => ({ ...current, ...change }));
    setReason(null);
    resetSave();
  }, [resetSave]);
  return { fields, update, save, sizing, reason };
}
