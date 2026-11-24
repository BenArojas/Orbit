import { useState } from "react";
import type { LiveSnapshot } from "./api";

export function useCatchUpVisibility(snapshot: LiveSnapshot | undefined) {
  const [awayOpen, setAwayOpen] = useState(false);
  const [dismissedUnmatchedSig, setDismissedUnmatchedSig] = useState("");

  const unmatchedSig = snapshot?.catch_up.has_unmatched
    ? `${snapshot.catch_up.unmatched_execution_count}:${snapshot.catch_up.unmatched_position_changes.map((c) => `${c.conid}:${c.broker_quantity}`).join(",")}`
    : "";
  const showCatchUp = awayOpen || (Boolean(unmatchedSig) && unmatchedSig !== dismissedUnmatchedSig);

  return { awayOpen, setAwayOpen, dismissedUnmatchedSig, setDismissedUnmatchedSig, unmatchedSig, showCatchUp };
}
