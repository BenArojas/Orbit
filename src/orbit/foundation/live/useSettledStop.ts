import { useEffect, useState } from "react";

export function useSettledStop(newStop: string) {
  const [settledStop, setSettledStop] = useState(newStop);
  useEffect(() => {
    const timer = setTimeout(() => setSettledStop(newStop), 180);
    return () => clearTimeout(timer);
  }, [newStop]);
  return settledStop;
}
