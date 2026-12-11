import { useState, type Dispatch, type SetStateAction } from "react";
import { Button } from "@ui-sdk/react/button";
import { useFoundationPreferences } from "../preferences";
import { fmtMoney, type LiveHolding } from "./api";

export function HoldingProtectRow({
  h,
  protectStop,
  setProtectStop,
  onCancel,
  protectHolding,
  adoptHolding,
}: {
  h: LiveHolding;
  protectStop: string;
  setProtectStop: Dispatch<SetStateAction<string>>;
  onCancel: () => void;
  protectHolding: { isPending: boolean; mutate: (args: { conid: number; stop: string }) => void };
  adoptHolding?: { isPending: boolean; mutate: (args: { conid: number; stop: string; target: string }) => void };
}) {
  const proDetails = useFoundationPreferences((s) => s.proDetails);
  const defaultTarget = h.market_price ? (Number(h.market_price) * 1.1).toFixed(2) : "";
  const [adoptTarget, setAdoptTarget] = useState(defaultTarget);
  const presets = h.protect_presets ?? [];

  return (
    <tr className="holding-protect-row" data-agent-hidden="">
      <td colSpan={11}>
        <div className="holding-protect-bar">
          <div className="holding-protect-meta">
            <strong>Protect {h.symbol}</strong>
            <span>{h.quantity} shares · current {fmtMoney(h.market_price)} · GTC stop order</span>
          </div>
          {presets.length > 0 && (
            <div className="holding-protect-presets" role="group" aria-label={`Quick stops for ${h.symbol}`}>
              {presets.map((p) => (
                <Button
                  key={p.id}
                  type="button"
                  onClick={() => setProtectStop(p.price)}
                >
                  {proDetails ? p.pro_label : p.label} (${p.price})
                </Button>
              ))}
            </div>
          )}
          <div className="live-protect-form">
            <input
              aria-label={`Protective stop for ${h.symbol}`}
              inputMode="decimal"
              placeholder="Stop $"
              value={protectStop}
              onChange={(e) => setProtectStop(e.target.value)}
            />
            <Button
              className="holding-protect-submit"
              disabled={!protectStop || protectHolding.isPending}
              onClick={() => protectHolding.mutate({ conid: h.conid, stop: protectStop })}
            >
              Place GTC stop
            </Button>
            {adoptHolding && !h.is_orbit && (
              <>
                <input
                  aria-label={`Target for adopting ${h.symbol}`}
                  inputMode="decimal"
                  placeholder="Target $"
                  value={adoptTarget}
                  onChange={(e) => setAdoptTarget(e.target.value)}
                />
                <Button
                  disabled={!protectStop || !adoptTarget || adoptHolding.isPending}
                  onClick={() => adoptHolding.mutate({ conid: h.conid, stop: protectStop, target: adoptTarget })}
                >
                  Adopt into Orbit
                </Button>
              </>
            )}
            <Button onClick={onCancel}>Cancel</Button>
          </div>
        </div>
      </td>
    </tr>
  );
}
