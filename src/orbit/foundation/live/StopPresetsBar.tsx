import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { toast } from "sonner";
import { useFoundationPreferences } from "../preferences";
import { RiskReducingButton } from "../safety";
import { liveApi, liveError, type LiveOrbitTrade } from "./api";
import { LIVE_KEY } from "./liveKeys";

export function StopPresetsBar({
  trade,
  onTighten,
  tightenPending,
}: {
  trade: LiveOrbitTrade;
  onTighten: (price: string) => void;
  tightenPending: boolean;
}) {
  const proDetails = useFoundationPreferences((s) => s.proDetails);
  const [trailOpen, setTrailOpen] = useState(false);
  const [trailType, setTrailType] = useState<"TRAIL" | "TRAIL LIMIT">("TRAIL");
  const [trailPct, setTrailPct] = useState("2");
  const [limitOffset, setLimitOffset] = useState("0.10");
  const client = useQueryClient();

  const presets = useQuery({
    queryKey: ["live", "stop-presets", trade.plan_id],
    queryFn: () => liveApi.stopPresets(trade.plan_id),
    enabled: trade.can_modify_stop && trade.instrument === "stock",
    staleTime: 20_000,
    retry: false,
  });

  const trailMutation = useMutation({
    mutationFn: () => liveApi.trailingStop(trade.plan_id, {
      order_type: trailType,
      trail_percent: trailPct,
      limit_offset: trailType === "TRAIL LIMIT" ? limitOffset : undefined,
    }),
    onSuccess: async () => {
      toast.success(`Converted ${trade.symbol} stop to IBKR ${trailType}.`);
      setTrailOpen(false);
      await client.invalidateQueries({ queryKey: LIVE_KEY });
    },
  });

  if (!trade.can_modify_stop || trade.instrument !== "stock") return null;
  const items = presets.data?.presets ?? [];

  return (
    <div className="stop-presets-bar" data-agent-hidden="" aria-label="Structural stop presets">
      <div className="stop-presets-row">
        <span>Quick tighten:</span>
        {items.map((preset) => (
          <RiskReducingButton
            key={preset.id}
            disabled={!preset.eligible || tightenPending}
            label={`${proDetails ? preset.pro_label : preset.label} ($${preset.price})`}
            onAction={() => onTighten(preset.price)}
          />
        ))}
        <Button type="button" onClick={() => setTrailOpen((v) => !v)}>
          {trailOpen ? "Hide trailing stop" : "IBKR Trail stop…"}
        </Button>
      </div>
      {trailOpen && (
        <div className="trail-stop-form">
          <select aria-label="Trailing stop type" value={trailType} onChange={(e) => setTrailType(e.target.value as "TRAIL" | "TRAIL LIMIT")}>
            <option value="TRAIL">TRAIL (Market)</option>
            <option value="TRAIL LIMIT">TRAIL LIMIT</option>
          </select>
          <label>
            Trail %
            <input inputMode="decimal" value={trailPct} onChange={(e) => setTrailPct(e.target.value)} />
          </label>
          {trailType === "TRAIL LIMIT" && (
            <label>
              Limit offset ($)
              <input inputMode="decimal" value={limitOffset} onChange={(e) => setLimitOffset(e.target.value)} />
            </label>
          )}
          <RiskReducingButton
            disabled={trailMutation.isPending}
            label={`Apply ${trailType}`}
            onAction={() => trailMutation.mutate()}
          />
          {trailMutation.error && <p role="alert">{liveError(trailMutation.error)}</p>}
        </div>
      )}
    </div>
  );
}
