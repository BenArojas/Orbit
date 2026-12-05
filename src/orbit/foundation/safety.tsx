import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@ui-sdk/react/button";

export function isTyping(event: KeyboardEvent) {
  return event.composedPath().some((node) => node instanceof HTMLElement && (
    node.isContentEditable || node.matches("input, textarea, select, [role='textbox'], [role='combobox']")
  ));
}

export function useTradeShortcuts(onAction: (action: string) => void) {
  useEffect(() => {
    const keydown = (event: KeyboardEvent) => {
      if (!event.isTrusted || event.repeat || event.isComposing || isTyping(event) ||
          event.ctrlKey || event.metaKey || event.altKey || !event.shiftKey) return;
      const action = ({ e: "Exit", f: "Flatten Orbit trades" } as Record<string, string>)[event.key.toLowerCase()];
      if (action) { event.preventDefault(); onAction(action); }
    };
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, [onAction]);
}

export interface RiskAddingButtonProps {
  label: string;
  revision: string;
  onAction: () => void;
  onHoldStart?: () => void;
}

export function RiskAddingButton({ label, revision, onAction, onHoldStart }: RiskAddingButtonProps) {
  const [holding, setHolding] = useState(false);
  const currentRevision = useRef(revision);
  currentRevision.current = revision;
  const hold = useRef<{ timer: ReturnType<typeof setTimeout>; revision: string; started: number } | null>(null);

  const cancel = () => {
    if (hold.current) clearTimeout(hold.current.timer);
    hold.current = null;
    setHolding(false);
  };
  useLayoutEffect(() => {
    cancel();
    return () => { if (hold.current) clearTimeout(hold.current.timer); hold.current = null; };
  }, [revision]);
  useEffect(() => {
    const hidden = () => { if (document.hidden) cancel(); };
    const release = (event: KeyboardEvent) => { if ([" ", "Enter", "Escape"].includes(event.key)) cancel(); };
    window.addEventListener("blur", cancel);
    window.addEventListener("pointerup", cancel);
    window.addEventListener("pointercancel", cancel);
    window.addEventListener("keyup", release);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      window.removeEventListener("blur", cancel);
      window.removeEventListener("pointerup", cancel);
      window.removeEventListener("pointercancel", cancel);
      window.removeEventListener("keyup", release);
      document.removeEventListener("visibilitychange", hidden);
    };
  }, []);

  const start = (trusted: boolean) => {
    if (!trusted || hold.current) return;
    const started = performance.now();
    const finish = () => {
      const pending = hold.current;
      if (!pending || pending.revision !== currentRevision.current || document.hidden) { cancel(); return; }
      const remaining = 400 - (performance.now() - pending.started);
      if (remaining > 0) { pending.timer = setTimeout(finish, remaining); return; }
      cancel();
      onAction();
    };
    hold.current = { revision, started, timer: setTimeout(finish, 400) };
    setHolding(true);
    onHoldStart?.();
  };

  return <Button className="risk-hold" data-holding={holding} data-agent-hidden=""
    data-agent-confirm="Requires a human hold for 400 ms" aria-label={label}
    aria-describedby="hold-help"
    onPointerDown={(event) => { if (event.button === 0 && event.isPrimary) start(event.nativeEvent.isTrusted); }}
    onPointerLeave={cancel} onPointerCancel={cancel} onLostPointerCapture={cancel} onBlur={cancel}
    onKeyDown={(event) => {
      if (![" ", "Enter"].includes(event.key)) return;
      event.preventDefault();
      if (!event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey && !event.nativeEvent.isComposing) start(event.nativeEvent.isTrusted);
    }}
    onKeyUp={cancel} onClick={(event) => event.preventDefault()}>
    {label}<span aria-hidden="true">{holding ? "Holding…" : "Hold 0.4 s"}</span>
  </Button>;
}

export function RiskReducingButton({ label, onAction, disabled = false }: {
  label: string; onAction: () => void; disabled?: boolean;
}) {
  return <Button data-agent-hidden="" disabled={disabled} onClick={(event) => { if (!disabled && event.nativeEvent.isTrusted) onAction(); }}>{label}</Button>;
}
