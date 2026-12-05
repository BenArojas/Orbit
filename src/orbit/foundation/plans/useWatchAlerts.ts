import { useEffect, useRef } from "react";
import type { WatchStatus } from "@/types/planWatch";

function playAlertTone() {
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(880, ctx.currentTime);
    gain.gain.setValueAtTime(0.08, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.25);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.26);
  } catch { /* audio blocked by browser autoplay policy */ }
}

function sendDesktopNotice(title: string, body: string) {
  if (typeof Notification === "undefined") return;
  if (Notification.permission === "granted") {
    new Notification(title, { body });
  }
}

export function useWatchAlerts({
  symbol,
  status,
  audioEnabled,
  desktopEnabled,
}: {
  symbol: string;
  status: WatchStatus["status"] | undefined;
  audioEnabled: boolean;
  desktopEnabled: boolean;
}) {
  const prevStatus = useRef<WatchStatus["status"] | undefined>(undefined);

  useEffect(() => {
    const prior = prevStatus.current;
    prevStatus.current = status;
    if (!status || status === prior) return;
    if (status !== "at_entry" && status !== "near") return;
    if (audioEnabled) playAlertTone();
    if (desktopEnabled) {
      const label = status === "at_entry" ? "reached your entry level" : "is near your entry level";
      sendDesktopNotice(`Orbit Watch: ${symbol}`, `${symbol} ${label}.`);
    }
  }, [symbol, status, audioEnabled, desktopEnabled]);
}
