import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BROKER_SESSION_KEY } from "@/context/BrokerSessionContext";
import { useSidecar } from "@/hooks/useSidecar";
import { twsApi, TWS_CONNECT_DEFAULTS } from "@/modules/tws-execution-assistant/api";

// Same key as TwsExecutionAssistantModule — shares TanStack Query cache.
const TWS_STATUS_KEY = ["tws-status"] as const;

const PORT_PRESETS = [
  { port: 4002, label: "IB Gateway paper (4002)" },
  { port: 7497, label: "TWS paper (7497)" },
] as const;

type Tone = "green" | "amber" | "red";

function toneColor(tone: Tone): string {
  return tone === "green"
    ? "var(--clr-green)"
    : tone === "amber"
      ? "var(--clr-orange)"
      : "var(--clr-red)";
}

export function GatewayStatusPill() {
  const queryClient = useQueryClient();
  const sidecar = useSidecar();
  const { data: twsStatus } = useQuery({
    queryKey: TWS_STATUS_KEY,
    queryFn: twsApi.getStatus,
    enabled: sidecar.status === "ready",
    refetchInterval: 5000,
    staleTime: 2000,
  });

  const isTwsConnected = twsStatus?.connected === true;
  const isTwsReady = !isTwsConnected && twsStatus?.api_server_available === true;

  const [port, setPort] = useState<number>(TWS_CONNECT_DEFAULTS.port);

  const onSession = (result: Awaited<ReturnType<typeof twsApi.connect>>) => {
    queryClient.setQueryData(TWS_STATUS_KEY, result);
    queryClient.invalidateQueries({ queryKey: BROKER_SESSION_KEY });
    queryClient.invalidateQueries({ queryKey: ["gateway-status"] });
  };
  const connectMutation = useMutation({
    mutationFn: () => twsApi.connect({ ...TWS_CONNECT_DEFAULTS, port }),
    onSuccess: onSession,
  });
  const disconnectMutation = useMutation({
    mutationFn: twsApi.disconnect,
    onSuccess: onSession,
  });

  const [open, setOpen] = useState(!isTwsConnected);
  const containerRef = useRef<HTMLDivElement>(null);

  // Close automatically once the broker is connected.
  useEffect(() => {
    if (isTwsConnected) setOpen(false);
  }, [isTwsConnected]);

  // Click-outside + Escape close the popover.
  useEffect(() => {
    if (!open) return;
    function onPointerDown(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const { tone, label }: { tone: Tone; label: string } = (() => {
    if (isTwsConnected) return { tone: "green", label: "TWS" };
    if (isTwsReady) return { tone: "green", label: "TWS ready" };
    return { tone: "red", label: "disconnected" };
  })();

  // TWS popover section text
  const twsStatusLabel = isTwsConnected
    ? "Connected"
    : isTwsReady
      ? "Ready"
      : "Not available";
  const twsStatusColor = isTwsConnected || isTwsReady ? "text-emerald-400" : "text-[var(--text-3)]";
  const twsHint = isTwsConnected
    ? null
    : isTwsReady
      ? "TWS / IB Gateway is running. Connect Orbit to use broker data."
      : "Start TWS or IB Gateway with the API enabled, then connect.";
  const actionError = connectMutation.error || disconnectMutation.error;
  const connectError = sidecar.error
    ?? (actionError instanceof Error ? actionError.message : null)
    ?? (connectMutation.data?.adapter_state === "error"
      ? `Could not connect to IB Gateway / TWS on port ${port}. Check the API port and that no other Orbit process is using client ID 1.`
      : null);
  const busy = sidecar.status !== "ready" || connectMutation.isPending || disconnectMutation.isPending;

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex items-center gap-2 rounded-full border border-border bg-[var(--bg-2)] px-3 py-1 text-[11px] font-medium text-[var(--text-2)] transition-colors hover:border-[var(--clr-cyan)]"
      >
        <span
          className="inline-block h-2 w-2 rounded-full"
          style={{ background: toneColor(tone), boxShadow: `0 0 6px ${toneColor(tone)}` }}
        />
        IBKR · {label}
        <span className="text-[var(--text-3)]">▾</span>
      </button>

      {open && (
        <div className="absolute right-0 top-[calc(100%+8px)] z-50 w-[320px] rounded-xl border border-border bg-[var(--bg-2)] p-3 shadow-[0_8px_30px_rgba(0,0,0,0.5)]">
          {/* TWS / IB Gateway section */}
          <div className="mb-1 flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-3)]">
              TWS / IB Gateway
            </span>
            <span className={`text-[11px] font-medium ${twsStatusColor}`}>
              {twsStatusLabel}
            </span>
          </div>
          {sidecar.status === "starting" && (
            <p role="status" className="mb-2 text-[11px]">Starting Orbit backend…</p>
          )}
          {twsHint && (
            <p className="mb-2 text-[11px] text-[var(--text-3)]">{twsHint}</p>
          )}

          {isTwsConnected ? (
            <button
              type="button"
              onClick={() => disconnectMutation.mutate()}
              disabled={busy}
              className="mb-1 w-full rounded-md border border-border bg-[var(--bg-1)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-2)] transition-colors hover:border-[var(--clr-red)] disabled:opacity-50"
            >
              {disconnectMutation.isPending ? "Disconnecting…" : "Disconnect"}
            </button>
          ) : (
            <div className="mb-1 flex items-center gap-2">
              <select
                aria-label="Paper API port"
                value={port}
                onChange={(e) => setPort(Number(e.target.value))}
                disabled={busy}
                className="flex-1 rounded-md border border-border bg-[var(--bg-1)] px-2 py-1.5 text-[12px] text-[var(--text-2)] disabled:opacity-50"
              >
                {PORT_PRESETS.map((p) => (
                  <option key={p.port} value={p.port}>
                    {p.label}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => connectMutation.mutate()}
                disabled={busy}
                className="rounded-md border border-[var(--clr-cyan)] bg-[var(--bg-1)] px-3 py-1.5 text-[12px] font-medium text-[var(--clr-cyan)] transition-colors hover:bg-[var(--clr-cyan)]/10 disabled:opacity-50"
              >
                {connectMutation.isPending ? "Connecting…" : "Connect"}
              </button>
            </div>
          )}
          {connectError && (
            <p role="alert" className="mb-2 text-[11px] text-[var(--clr-red)]">{connectError}</p>
          )}


        </div>
      )}
    </div>
  );
}
