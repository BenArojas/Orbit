import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { toast } from "sonner";
import { RiskAddingButton, RiskReducingButton } from "../safety";
import { fmtMoney, fmtSignedMoney, liveApi, liveError, type LiveHolding, type LiveSnapshot, type WorkingOrder } from "./api";

type ViewMode = "list" | "treemap" | "leaders";
type LeaderSort = "pct" | "gain" | "size";

interface TreeBox {
  item: LiveHolding;
  x: number;
  y: number;
  w: number;
  h: number;
}

function layoutTreemap(items: LiveHolding[], width: number, height: number): TreeBox[] {
  const positive = items
    .map((item) => ({ item, val: Math.max(0, Number(item.market_value ?? "0")) }))
    .filter((entry) => entry.val > 0)
    .sort((a, b) => b.val - a.val);
  const out: TreeBox[] = [];
  let rest = positive;
  let x = 0, y = 0, w = width, h = height;
  while (rest.length > 0) {
    const total = rest.reduce((sum, entry) => sum + entry.val, 0);
    if (total <= 0) break;
    const horiz = w >= h;
    const side = horiz ? h : w;
    let row: typeof rest = [];
    let best = Infinity;
    for (const candidate of rest) {
      const next = [...row, candidate];
      const sum = next.reduce((acc, entry) => acc + entry.val, 0);
      const len = (sum / total) * (horiz ? w : h);
      const worst = Math.max(...next.map((entry) => {
        const l2 = (entry.val / sum) * side;
        return Math.max(len / Math.max(l2, 1e-6), l2 / Math.max(len, 1e-6));
      }));
      if (worst > best) break;
      best = worst;
      row = next;
    }
    const sum = row.reduce((acc, entry) => acc + entry.val, 0);
    const len = (sum / total) * (horiz ? w : h);
    let offset = 0;
    for (const entry of row) {
      const l2 = (entry.val / sum) * side;
      out.push(horiz ? { item: entry.item, x, y: y + offset, w: len, h: l2 } : { item: entry.item, x: x + offset, y, w: l2, h: len });
      offset += l2;
    }
    if (horiz) { x += len; w -= len; } else { y += len; h -= len; }
    rest = rest.slice(row.length);
  }
  return out;
}

function pctLabel(pct: number | null) {
  if (pct == null || !Number.isFinite(pct)) return "Unavailable";
  return `${pct >= 0 ? "+" : "-"}${Math.abs(pct).toFixed(1)}%`;
}

function boxColor(pct: number | null) {
  const val = pct ?? 0;
  const strength = Math.round(16 + Math.min(1, Math.abs(val) / 40) * 44);
  return `color-mix(in srgb, ${val >= 0 ? "var(--up)" : "var(--down)"} ${strength}%, var(--card))`;
}

export function HoldingsPanel({ snapshot }: { snapshot: LiveSnapshot }) {
  const client = useQueryClient();
  const [view, setView] = useState<ViewMode>("list");
  const [sort, setSort] = useState<LeaderSort>("pct");
  const [protectingConid, setProtectingConid] = useState<number | null>(null);
  const [protectStop, setProtectStop] = useState("");
  const [hovered, setHovered] = useState<LiveHolding | null>(null);

  const closeHolding = useMutation({
    mutationFn: (conid: number) => liveApi.closeHolding(conid),
    onSuccess: async (res) => {
      toast.info(`Submitted market close for ${res.symbol}.`);
      await client.invalidateQueries({ queryKey: ["live-snapshot"] });
    },
  });

  const protectHolding = useMutation({
    mutationFn: ({ conid, stop }: { conid: number; stop: string }) => liveApi.protectHolding(conid, stop),
    onSuccess: async (res) => {
      toast.success(`Protective GTC stop placed on ${res.symbol} at $${res.stop_price}.`);
      setProtectingConid(null);
      setProtectStop("");
      await client.invalidateQueries({ queryKey: ["live-snapshot"] });
    },
  });

  const cancelWorking = useMutation({
    mutationFn: ({ order, hold }: { order: WorkingOrder; hold: boolean }) =>
      liveApi.cancelWorkingOrder(order.order_id, hold),
    onSuccess: async (res) => {
      toast[res.kind === "protect" ? "warning" : "info"](
        res.kind === "protect" ? "Protective stop removed. This holding has no stop now." : "Working entry order canceled.",
      );
      await client.invalidateQueries({ queryKey: ["live-snapshot"] });
    },
  });

  const otherHoldings = useMemo(() => snapshot.holdings.filter((h) => !h.is_orbit), [snapshot.holdings]);
  const treeBoxes = useMemo(() => layoutTreemap(snapshot.holdings, 640, 260), [snapshot.holdings]);
  const sortedLeaders = useMemo(() => {
    const keyFn = (h: LiveHolding) => (
      sort === "pct" ? (h.unrealized_pct ?? -Infinity)
        : sort === "gain" ? Number(h.unrealized_pnl ?? "-999999999")
          : Number(h.market_value ?? "0")
    );
    return [...snapshot.holdings].sort((a, b) => keyFn(b) - keyFn(a));
  }, [snapshot.holdings, sort]);

  const acct = snapshot.account_summary;
  const totalValue = snapshot.holdings.reduce((sum, h) => sum + Math.max(0, Number(h.market_value ?? "0")), 0);

  return <>
    <section className="foundation-card" aria-label="Everything else you hold">
      <div className="live-header">
        <div>
          <h2>Everything else you hold</h2>
          <p>Positions Orbit did not open, from IB Gateway. Flatten Orbit trades never closes these; close them individually.</p>
        </div>
        <div className="live-seg" role="group" aria-label="Holdings view">
          {(["list", "treemap", "leaders"] as const).map((mode) => (
            <Button key={mode} aria-pressed={view === mode} onClick={() => setView(mode)}>
              {mode === "list" ? "List" : mode === "treemap" ? "Treemap" : "Leaders"}
            </Button>
          ))}
        </div>
      </div>

      <div className="live-acct-strip live-mono" aria-label="Account summary">
        <div><span>Account value</span><strong>{fmtMoney(acct.account_value)}</strong></div>
        <div><span>Invested</span><strong>{fmtMoney(acct.invested)}</strong></div>
        <div><span>Cash</span><strong>{fmtMoney(acct.cash)}</strong></div>
        <div><span>Buying power</span><strong>{fmtMoney(acct.buying_power)}</strong></div>
        <div>
          <span>Today</span>
          <strong className={Number(acct.day_pnl ?? "0") >= 0 ? "live-up" : "live-down"}>{fmtSignedMoney(acct.day_pnl)}</strong>
        </div>
      </div>

      {view === "list" && (
        otherHoldings.length === 0 ? <p>No other holdings reported.</p> : (
          <div className="live-table-wrap">
            <table className="live-table">
              <thead>
                <tr>
                  <th>Holding</th>
                  <th className="num">Qty</th>
                  <th className="num">Avg</th>
                  <th className="num">Price</th>
                  <th className="num">Value</th>
                  <th className="num">Gain</th>
                  <th className="num">Today</th>
                  <th className="num">vs S&amp;P · 3M</th>
                  <th>Protection</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {otherHoldings.map((h) => {
                  const gainPos = Number(h.unrealized_pnl ?? "0") >= 0;
                  const dayPos = Number(h.daily_pnl ?? "0") >= 0;
                  return <tr key={h.conid}>
                    <td>
                      <strong>{h.label}</strong>{" "}
                      {h.is_option && <span className="live-opt-badge">Option</span>}
                      <div>
                        {h.is_option
                          ? `Expires ${h.expiry ?? "unknown"}${h.dte != null ? ` · ${h.dte} days left` : ""} · ${h.multiplier}x`
                          : h.sec_type}
                      </div>
                    </td>
                    <td className="num live-mono">{h.quantity}</td>
                    <td className="num live-mono">${h.avg_cost}</td>
                    <td className="num live-mono">{fmtMoney(h.market_price)}</td>
                    <td className="num live-mono">{fmtMoney(h.market_value)}</td>
                    <td className={`num live-mono ${gainPos ? "live-up" : "live-down"}`}>
                      {fmtSignedMoney(h.unrealized_pnl)}
                      <div>{pctLabel(h.unrealized_pct)}</div>
                    </td>
                    <td className={`num live-mono ${dayPos ? "live-up" : "live-down"}`}>{fmtSignedMoney(h.daily_pnl)}</td>
                    <td className="num live-mono">
                      {h.vs_spy_3m != null ? `${h.vs_spy_3m >= 0 ? "+" : ""}${h.vs_spy_3m.toFixed(1)} pts` : "Unavailable"}
                    </td>
                    <td>
                      {h.protection_status === "protected" && <span>Stop at ${h.stop_price}</span>}
                      {h.protection_status === "option_defined_risk" && <span>At risk: {fmtMoney(h.at_risk_value)}</span>}
                      {h.protection_status === "no_stop" && <span className="live-warn-badge">No stop</span>}
                    </td>
                    <td data-agent-hidden="">
                      <div className="live-actions" style={{ marginTop: 0 }}>
                        {h.protection_status === "no_stop" && !h.is_option && (
                          <Button
                            disabled={!snapshot.connected}
                            onClick={() => {
                              setProtectingConid(protectingConid === h.conid ? null : h.conid);
                              const fallback = h.market_price ? (Number(h.market_price) * 0.95).toFixed(2) : "";
                              setProtectStop(fallback);
                            }}
                          >
                            Protect it
                          </Button>
                        )}
                        <RiskReducingButton
                          disabled={!snapshot.connected || closeHolding.isPending}
                          label={`Close ${h.symbol}`}
                          onAction={() => { if (snapshot.connected) closeHolding.mutate(h.conid); }}
                        />
                      </div>
                      {protectingConid === h.conid && (
                        <div className="live-protect-form">
                          <input
                            aria-label={`Protective stop for ${h.symbol}`}
                            inputMode="decimal"
                            placeholder="Stop $"
                            value={protectStop}
                            onChange={(e) => setProtectStop(e.target.value)}
                          />
                          <Button
                            disabled={!protectStop || protectHolding.isPending}
                            onClick={() => protectHolding.mutate({ conid: h.conid, stop: protectStop })}
                          >
                            Place GTC stop
                          </Button>
                        </div>
                      )}
                    </td>
                  </tr>;
                })}
              </tbody>
            </table>
          </div>
        )
      )}

      {view === "treemap" && (
        <div className="live-treemap" aria-label="Holdings treemap">
          {treeBoxes.length === 0 ? <p>No valued holdings available for treemap.</p> : <>
            <svg viewBox="0 0 640 260" role="img" aria-label="Portfolio treemap by market value">
              <defs>
                <pattern id="orbit-opt-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                  <line x1="0" y1="0" x2="0" y2="7" stroke="var(--ink)" strokeOpacity="0.2" strokeWidth="2.5" />
                </pattern>
              </defs>
              {treeBoxes.map(({ item, x, y, w, h }) => {
                const rw = Math.max(0, w - 3);
                const rh = Math.max(0, h - 3);
                const showName = rh >= 28 && rw >= item.label.length * 7.2 + 16;
                const showSub = showName && rh >= 48 && rw >= 110;
                return <g key={item.conid} onMouseEnter={() => setHovered(item)} onMouseLeave={() => setHovered(null)}>
                  <rect x={x + 1.5} y={y + 1.5} width={rw} height={rh} rx="6" fill={boxColor(item.unrealized_pct)} />
                  {item.is_option && (
                    <rect x={x + 1.5} y={y + 1.5} width={rw} height={rh} rx="6" fill="url(#orbit-opt-hatch)" />
                  )}
                  {showName && <text x={x + 10} y={y + 20} fill="var(--ink)" fontSize="11" fontWeight="700">{item.label}</text>}
                  {showSub && <text x={x + 10} y={y + 36} fill="var(--ink2)" fontSize="10">{fmtMoney(item.market_value)} · {pctLabel(item.unrealized_pct)}</text>}
                </g>;
              })}
            </svg>
            <p>
              {hovered
                ? `${hovered.label} (${hovered.is_option ? "Option" : hovered.sec_type}): ${fmtMoney(hovered.market_value)} · ${pctLabel(hovered.unrealized_pct)} · ${fmtSignedMoney(hovered.unrealized_pnl)}`
                : "Size shows market value, color shows gain, diagonal stripes mark options."}
            </p>
            <div className="live-treemap-legend">
              {snapshot.holdings.map((h) => {
                const share = totalValue > 0 && h.market_value ? `${((Number(h.market_value) / totalValue) * 100).toFixed(0)}%` : "—";
                return <div key={h.conid} className="live-treemap-legend-item">
                  <span className={`live-treemap-swatch ${h.is_option ? "opt" : ""}`} style={{ backgroundColor: boxColor(h.unrealized_pct) }} />
                  <strong>{h.label}</strong>
                  {h.is_option && <span className="live-opt-badge">Option</span>}
                  <span className="live-mono">{fmtMoney(h.market_value)} ({share})</span>
                </div>;
              })}
            </div>
          </>}
        </div>
      )}

      {view === "leaders" && (
        <div aria-label="Holdings leaders">
          <div className="live-header">
            <span>Ranked by</span>
            <div className="live-seg" role="group" aria-label="Sort holdings leaders">
              {(["pct", "gain", "size"] as const).map((key) => (
                <Button key={key} aria-pressed={sort === key} onClick={() => setSort(key)}>
                  {key === "pct" ? "% gain" : key === "gain" ? "$ gain" : "Size"}
                </Button>
              ))}
            </div>
          </div>
          {sortedLeaders.length === 0 ? <p>No holdings to rank.</p> : (
            <div className="live-podium">
              {sortedLeaders.slice(0, 3).map((h, i) => (
                <div key={h.conid} className="live-podium-card">
                  <div className="live-mono">#{i + 1}</div>
                  <strong>{h.label}</strong> {h.is_option && <span className="live-opt-badge">Option</span>}
                  <div className={`live-mono ${Number(h.unrealized_pnl ?? "0") >= 0 ? "live-up" : "live-down"}`} style={{ fontSize: 18, fontWeight: 700, marginTop: 4 }}>
                    {sort === "pct" ? pctLabel(h.unrealized_pct) : sort === "gain" ? fmtSignedMoney(h.unrealized_pnl) : fmtMoney(h.market_value)}
                  </div>
                  <div className="live-mono">{fmtMoney(h.market_value)}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {closeHolding.error && <p role="alert">{liveError(closeHolding.error)}</p>}
      {protectHolding.error && <p role="alert">{liveError(protectHolding.error)}</p>}
    </section>

    <section className="foundation-card" aria-label="Working orders" data-agent-hidden="">
      <h2>Working orders</h2>
      <p>Non-Orbit orders resting at IBKR. Canceling an entry order is one click; removing a protective stop adds risk and requires a 0.4 s hold.</p>
      {snapshot.working_orders.length === 0 ? <p>No non-Orbit working orders.</p> : (
        <div className="live-table-wrap">
          <table className="live-table">
            <thead>
              <tr><th>Symbol</th><th>Order</th><th>Status</th><th>Action</th></tr>
            </thead>
            <tbody>
              {snapshot.working_orders.map((order) => (
                <tr key={order.order_id}>
                  <td><strong>{order.symbol}</strong></td>
                  <td>{order.description}</td>
                  <td className="live-mono">{order.status}</td>
                  <td>
                    {order.requires_hold ? (
                      <RiskAddingButton
                        label={`Remove protective stop #${order.order_id}`}
                        revision={`${order.order_id}:${order.stop_price ?? ""}:${order.status}`}
                        onAction={() => cancelWorking.mutate({ order, hold: true })}
                      />
                    ) : (
                      <RiskReducingButton
                        disabled={!snapshot.connected || cancelWorking.isPending}
                        label={`Cancel entry #${order.order_id}`}
                        onAction={() => cancelWorking.mutate({ order, hold: false })}
                      />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {cancelWorking.error && <p role="alert">{liveError(cancelWorking.error)}</p>}
    </section>
  </>;
}
