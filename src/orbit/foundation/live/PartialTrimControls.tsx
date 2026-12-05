import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { RiskReducingButton } from "../safety";
import { liveApi, liveError, type LiveOrbitTrade } from "./api";
import { LIVE_KEY } from "./liveKeys";

export function PartialTrimControls({ trade }: { trade: LiveOrbitTrade }) {
  const client = useQueryClient();
  const trim = useMutation({
    mutationFn: (fraction: "0.25" | "0.50") => liveApi.partialTrim(trade.plan_id, fraction),
    onSuccess: async (res) => {
      const suffix = res.protection_status === "verified" || res.protection_status === "pending_reconcile"
        ? `Surviving stops resized to ${res.surviving_quantity} shares (awaiting fill reconciliation).`
        : "Verify surviving stop protection.";
      toast.success(`Trimmed ${res.trimmed_quantity} ${trade.symbol}. ${suffix}`);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  if (!trade.can_partial_trim) return null;

  return (
    <div className="partial-trim-controls" data-agent-hidden="" aria-label="Partial trim">
      <RiskReducingButton
        disabled={trim.isPending}
        label="Trim 25%"
        onAction={() => trim.mutate("0.25")}
      />
      <RiskReducingButton
        disabled={trim.isPending}
        label="Trim 50%"
        onAction={() => trim.mutate("0.50")}
      />
      {trim.error && <p role="alert">{liveError(trim.error)}</p>}
    </div>
  );
}
