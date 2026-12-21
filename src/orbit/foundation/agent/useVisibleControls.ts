import { useCallback, useId, useLayoutEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import type { NativeControl, RegisterControls } from "@/types/agentControls";

export function useControlRegistry() {
  const [groups, setGroups] = useState<Record<string, NativeControl[]>>({});
  const registerControls = useCallback<RegisterControls>((id, controls) => {
    setGroups(current => {
      if (controls.length) return { ...current, [id]: controls };
      if (!current[id]) return current;
      const next = { ...current };
      delete next[id];
      return next;
    });
  }, []);
  return { registerControls, visible: Object.values(groups).flat() };
}

export function useVisibleControls(...names: (NativeControl | false | undefined)[]) {
  const register = useOutletContext<{ registerControls?: RegisterControls } | undefined>()?.registerControls;
  const id = useId();
  const group = names.filter(Boolean).join(",");
  useLayoutEffect(() => {
    if (!register || !group) return;
    register(id, group.split(",") as NativeControl[]);
    return () => register(id, []);
  }, [id, group, register]);
}
