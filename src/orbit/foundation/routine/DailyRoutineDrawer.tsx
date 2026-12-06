import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@ui-sdk/react/button";
import { CheckSquare } from "lucide-react";
import type { RoutinePhase } from "@/types/routine";
import { detectMarketPhase, ROUTINE_PHASE_LABELS, ROUTINE_STEPS } from "./routineModel";
import { useDailyRoutine } from "./useDailyRoutine";

const PHASES: RoutinePhase[] = ["pre_market", "open", "close"];

function RoutinePhaseControls({ phase, onPhase, onClose }: {
  phase: RoutinePhase; onPhase: (phase: RoutinePhase) => void; onClose: () => void;
}) {
  return <div className="routine-controls">
    <div className="routine-phases" role="group" aria-label="Market phase">
      {PHASES.map((item) => <Button key={item} type="button" aria-pressed={phase === item} onClick={() => onPhase(item)}>
        {ROUTINE_PHASE_LABELS[item]}
      </Button>)}
    </div>
    <Button type="button" className="routine-close" onClick={onClose}>Close</Button>
  </div>;
}

function RoutineStepList({ steps, completedIds, onToggle, onOpen }: {
  steps: typeof ROUTINE_STEPS; completedIds: readonly string[];
  onToggle: (id: string) => void; onOpen: (path: string) => void;
}) {
  return <ul className="routine-steps">
    {steps.map((step) => {
      const checked = completedIds.includes(step.id);
      return <li key={step.id} data-done={checked || undefined}>
        <label className="routine-step-label">
          <input type="checkbox" checked={checked} onChange={() => onToggle(step.id)} />
          <span className="routine-step-copy"><strong>{step.title}</strong><span>{step.description}</span></span>
        </label>
        <Button type="button" className="routine-cta" onClick={() => onOpen(step.path)}>{step.ctaLabel}</Button>
      </li>;
    })}
  </ul>;
}

export function DailyRoutineDrawer({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const [phase, setPhase] = useState<RoutinePhase>(() => detectMarketPhase());
  const { completedIds, toggleStep, resetIfNewDay } = useDailyRoutine();

  useEffect(() => {
    if (open) resetIfNewDay();
  }, [open, resetIfNewDay]);

  if (!open) return null;

  const steps = ROUTINE_STEPS.filter((s) => s.phase === phase);
  const doneCount = ROUTINE_STEPS.filter((s) => completedIds.includes(s.id)).length;

  return (
    <section className="daily-routine-drawer" aria-label="Today's Routine">
      <div className="routine-header">
        <div className="routine-title">
          <span className="routine-icon"><CheckSquare size={16} aria-hidden="true" /></span>
          <strong>Today&apos;s Routine</strong>
          <span className="routine-progress">
            {doneCount} of {ROUTINE_STEPS.length} complete
          </span>
        </div>
        <RoutinePhaseControls phase={phase} onPhase={setPhase} onClose={onClose} />
      </div>
      <RoutineStepList steps={steps} completedIds={completedIds} onToggle={toggleStep}
        onOpen={(path) => { navigate(path); onClose(); }} />
    </section>
  );
}
