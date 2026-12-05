import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@ui-sdk/react/button";
import type { RoutinePhase } from "@/types/routine";
import { detectMarketPhase, ROUTINE_PHASE_LABELS, ROUTINE_STEPS } from "./routineModel";
import { useDailyRoutine } from "./useDailyRoutine";

const PHASES: RoutinePhase[] = ["pre_market", "open", "close"];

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
    <section className="daily-routine-drawer foundation-card" aria-label="Today's Routine">
      <div className="routine-header">
        <div>
          <strong>Today&apos;s Routine</strong>
          <small>
            {doneCount} of {ROUTINE_STEPS.length} complete
          </small>
        </div>
        <div className="compare-seg" role="group" aria-label="Market phase">
          {PHASES.map((p) => (
            <Button key={p} aria-pressed={phase === p} onClick={() => setPhase(p)}>
              {ROUTINE_PHASE_LABELS[p]}
            </Button>
          ))}
        </div>
        <Button onClick={onClose}>Close</Button>
      </div>
      <ul className="routine-steps">
        {steps.map((step) => {
          const checked = completedIds.includes(step.id);
          return (
            <li key={step.id} data-done={checked || undefined}>
              <label>
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => toggleStep(step.id)}
                />
                <span>
                  <strong>{step.title}</strong>
                  <small>{step.description}</small>
                </span>
              </label>
              <Button
                onClick={() => {
                  navigate(step.path);
                  onClose();
                }}
              >
                {step.ctaLabel}
              </Button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
