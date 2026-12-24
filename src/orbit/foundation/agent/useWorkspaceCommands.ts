import { useLayoutEffect, useMemo, useRef } from "react";
import { workspaceActions, type WorkspaceCommands, type WorkspaceHandlers } from "@/types/agentActions";

export function useWorkspaceCommands(identity: string | null, handlers?: WorkspaceHandlers) {
  const current = useRef<WorkspaceHandlers | undefined>(undefined);
  const live = useRef<WorkspaceCommands | undefined>(undefined);
  const active = workspaceActions.filter(name => handlers?.[name]).join(",");
  const commands = useMemo<WorkspaceCommands | undefined>(() => {
    if (!identity || !active) return;
    const enabled = new Set(active.split(","));
    const available = workspaceActions.filter(name => enabled.has(name));
    const binding: WorkspaceCommands = {
      available,
      run(action, proposal, riskBudget, draftProposal) {
        if (live.current !== binding || !available.includes(action)) return false;
        if (action === "prepareAlert") return !!proposal && !!current.current?.prepareAlert?.(proposal);
        if (action === "draftSetupPlan") {
          const runDraft = current.current?.draftSetupPlan;
          if (!runDraft) return false;
          runDraft(draftProposal);
          return true;
        }
        const perform = current.current?.[action];
        if (!perform) return false;
        perform(action === "editPlan" ? riskBudget : undefined);
        return true;
      },
    };
    return binding;
  }, [identity, active]);
  useLayoutEffect(() => {
    live.current = commands;
    current.current = handlers;
    return () => { live.current = undefined; current.current = undefined; };
  }, [commands, handlers]);
  return commands;
}
