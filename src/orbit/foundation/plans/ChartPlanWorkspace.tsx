import { useEffect, useState, type ReactNode } from "react";
import { Plus } from "lucide-react";
import { Button } from "@ui-sdk/react/button";
import type { ChartPlanDraft, ChartPlanInstrument } from "@/types/chartPlanDraft";
import type { ChartPlanLevelDraft } from "@/types/chartPlanOverlay";
import { ChartPlanDraftEditor } from "./ChartPlanDraftEditor";
import type { Plan } from "./api";
import "./chartPlanWorkspace.css";

export function ChartPlanWorkspace({ instrument, chart, initialDraft, existingPlan, startOpen, onClose, onSaved, paperOnly }: {
  instrument: ChartPlanInstrument;
  chart: (draftPanel?: ReactNode, draftAction?: ReactNode, planLevels?: ChartPlanLevelDraft) => ReactNode;
  initialDraft?: ChartPlanDraft;
  existingPlan?: Plan;
  startOpen?: boolean;
  onClose?: () => void;
  onSaved?: (plan: Plan) => void;
  paperOnly?: boolean;
}) {
  const [open, setOpen] = useState(!!(startOpen || initialDraft || existingPlan));
  useEffect(() => { if (startOpen) setOpen(true); }, [startOpen]);
  const [planLevels, setPlanLevels] = useState<ChartPlanLevelDraft | undefined>(undefined);
  const draftAction = !open && <Button type="button" className="chart-draft-launch"
    onClick={() => setOpen(true)} data-agent-hidden=""><Plus size={16} aria-hidden="true" />Draft a plan</Button>;
  const draftPanel = open ? <ChartPlanDraftEditor instrument={instrument} initialDraft={initialDraft}
    existingPlan={existingPlan} onSaved={onSaved} onLevelsChange={setPlanLevels} paperOnly={paperOnly}
    close={() => { setOpen(false); setPlanLevels(undefined); onClose?.(); }} /> : undefined;
  return <section className="chart-plan-workspace" aria-label={`${instrument.symbol} chart and plan`}>
    {chart(draftPanel, draftAction, open ? planLevels : undefined)}
  </section>;
}
