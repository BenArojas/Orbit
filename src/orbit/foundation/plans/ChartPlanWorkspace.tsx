import { useState, type ReactNode } from "react";
import { Button } from "@ui-sdk/react/button";
import type { ChartPlanDraft, ChartPlanInstrument } from "@/types/chartPlanDraft";
import { ChartPlanDraftEditor } from "./ChartPlanDraftEditor";
import "./chartPlanWorkspace.css";

export function ChartPlanWorkspace({ instrument, chart, initialDraft, onClose }: {
  instrument: ChartPlanInstrument;
  chart: (draftPanel?: ReactNode) => ReactNode;
  initialDraft?: ChartPlanDraft;
  onClose?: () => void;
}) {
  const [open, setOpen] = useState(!!initialDraft);
  return <section className="chart-plan-workspace" aria-label={`${instrument.symbol} chart and plan`}>
    {!open && <div className="chart-plan-actions">
      <Button type="button" onClick={() => setOpen(true)} data-agent-hidden="">Draft a plan</Button>
    </div>}
    {chart(open ? <ChartPlanDraftEditor instrument={instrument} initialDraft={initialDraft}
      close={() => { setOpen(false); onClose?.(); }} /> : undefined)}
  </section>;
}
