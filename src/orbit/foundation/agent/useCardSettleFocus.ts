import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE = 'a[href], input:not(:disabled), select:not(:disabled), button:not(:disabled)';

/** Preserves keyboard focus inside an inline card when it transitions out of submitting/stage swaps. */
export function useCardSettleFocus(ref: RefObject<HTMLElement | null>, state: string) {
  const prevState = useRef(state);
  const hadFocus = useRef(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const onFocusIn = () => { hadFocus.current = true; };
    const onFocusOut = (event: FocusEvent) => {
      const next = event.relatedTarget as Node | null;
      if (next && !el.contains(next)) hadFocus.current = false;
    };
    el.addEventListener("focusin", onFocusIn);
    el.addEventListener("focusout", onFocusOut);
    return () => {
      el.removeEventListener("focusin", onFocusIn);
      el.removeEventListener("focusout", onFocusOut);
    };
  }, [ref]);

  useEffect(() => {
    const previous = prevState.current;
    prevState.current = state;
    if (previous === state || state === "submitting" || !hadFocus.current) return;
    const el = ref.current;
    if (!el) return;
    const active = document.activeElement;
    if (active && el.contains(active) && active !== el) return;
    const first = el.querySelector<HTMLElement>(FOCUSABLE);
    (first ?? el).focus();
  }, [ref, state]);
}
