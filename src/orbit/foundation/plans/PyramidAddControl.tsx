import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { RiskAddingButton } from "../safety";
import { useFoundationPreferences } from "../preferences";
import { planError, plansApi, type Draft } from "./api";
import { PLANS_KEY } from "./planKeys";
import type { LiveOrbitTrade } from "../live/api";

export function PyramidAddControl({ trade }: { trade: LiveOrbitTrade }) {
  const enabled = useFoundationPreferences((s) => s.enablePyramidAdds);
  const [open, setOpen] = useState(false);
  const [budget, setBudget] = useState("250");
  const client = useQueryClient();

  const createAdd = useMutation({
    mutationFn: async () => {
      const entry = trade.current_price ?? trade.avg_entry ?? "0";
      const stop = trade.current_stop ?? trade.avg_entry ?? "0";
      const target = trade.targets[trade.targets.length - 1]?.price ?? String((Number(entry) * 1.05).toFixed(2));
      const draft: Draft = {
        conid: trade.conid,
        instrument: "stock",
        direction: trade.direction ?? "long",
        parent_plan_id: trade.plan_id,
        entry,
        trigger: null,
        stop,
        targets: [target],
        risk_budget: budget,
        horizon: trade.horizon,
        entry_expires_at: null,
        playbook: null,
        watching: false,
      };
      return plansApi.create(draft);
    },
    onSuccess: async () => {
      setOpen(false);
      await client.invalidateQueries({ queryKey: PLANS_KEY });
    },
  });

  if (!enabled || trade.instrument !== "stock") return null;
  const unlocked = Boolean(trade.can_pyramid_add);

  return (
    <div className="pyramid-add-control" data-agent-hidden="">
      {!unlocked ? (
        <Button type="button" disabled title="Move Lot 1 stop to breakeven or better to unlock pyramid adds.">
          Add Lot 2 (locked until breakeven)
        </Button>
      ) : !open ? (
        <Button type="button" onClick={() => setOpen(true)}>Add Lot 2 (Pyramid)…</Button>
      ) : (
        <div className="pyramid-inline-form">
          <label>
            Lot 2 risk budget ($)
            <input inputMode="decimal" value={budget} onChange={(e) => setBudget(e.target.value)} />
          </label>
          <RiskAddingButton
            label="Create Lot 2 plan"
            revision={`${trade.plan_id}:${budget}:${trade.current_stop ?? ""}`}
            onAction={() => createAdd.mutate()}
          />
          <Button type="button" onClick={() => setOpen(false)}>Cancel</Button>
          {createAdd.error && <p role="alert">{planError(createAdd.error)}</p>}
        </div>
      )}
    </div>
  );
}
