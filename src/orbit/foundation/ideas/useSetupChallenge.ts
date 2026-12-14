import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { agentApi } from "@/services/agentApi";
import type { DiscoveryState } from "@/types/ideasDiscovery";
import type { ComparisonState } from "@/types/setupComparison";
import type {
  ChallengeAvailability,
  ChallengeBinding,
  ChallengeControl,
  ChallengeState,
} from "@/types/setupChallenge";
import { bindChallenge, toChallengeRequest, verifyChallenge } from "./domain/setupChallenge";

const CLIENT_TIMEOUT_MS = 8_000;

interface ChallengeRecord {
  key: string | null;
  state: ChallengeState;
}

interface FlightRefs {
  controller: AbortController | null;
  timer: ReturnType<typeof setTimeout> | null;
  generation: number;
  inFlight: boolean;
}

function retentionKeyFor(binding: ChallengeBinding | null): string | null {
  if (!binding) return null;
  return JSON.stringify([
    binding.fingerprint,
    binding.capabilityKey,
    binding.selectedRef,
    binding.peerRefs,
    binding.sectorRef,
    binding.orderedConids,
  ]);
}

function refKeyFor(binding: ChallengeBinding | null): string | null {
  if (!binding) return null;
  return `${binding.selectedRef}|${binding.peerRefs.join(",")}|${binding.sectorRef ?? ""}`;
}

function buildAnnouncement(state: ChallengeState): string {
  switch (state.kind) {
    case "pending":
      return "Checking the comparison.";
    case "reviewed":
      return `Agent challenge: ${state.view.title}.`;
    case "abstained":
      return `${state.title}. ${state.detail}`;
    case "server_changed":
      return "Evidence changed before the review completed.";
    case "unavailable":
      return `${state.title}. ${state.detail}`;
    case "disabled":
      return state.detail;
    default:
      return "";
  }
}

function clearTimer(flight: FlightRefs): void {
  if (flight.timer !== null) {
    clearTimeout(flight.timer);
    flight.timer = null;
  }
}

function abortFlight(flight: FlightRefs): void {
  flight.generation += 1;
  flight.inFlight = false;
  clearTimer(flight);
  if (flight.controller) {
    flight.controller.abort();
    flight.controller = null;
  }
}

function settleReply(
  flight: FlightRefs,
  gen: number,
  signal: AbortSignal,
  reply: unknown,
  bound: ChallengeBinding,
  requestId: string,
  boundKey: string | null,
  boundRefKey: string | null,
  onRecord: (rec: ChallengeRecord) => void,
  onDisabled: (capKey: string) => void,
  onRejected: (refKey: string | null) => void,
): void {
  if (gen !== flight.generation || signal.aborted) return;
  clearTimer(flight);
  flight.inFlight = false;
  flight.controller = null;
  const verified = verifyChallenge(reply, bound, requestId, Date.now());
  if (verified.kind === "disabled") onDisabled(bound.capabilityKey);
  else if (verified.kind === "server_changed" ||
      (verified.kind === "unavailable" && verified.code === "evidence_unavailable")) onRejected(boundRefKey);
  onRecord({ key: boundKey, state: verified });
}

function settleError(
  flight: FlightRefs,
  gen: number,
  signal: AbortSignal,
  boundKey: string | null,
  onRecord: (rec: ChallengeRecord) => void,
): void {
  if (gen !== flight.generation || signal.aborted) return;
  clearTimer(flight);
  flight.inFlight = false;
  flight.controller = null;
  onRecord({
    key: boundKey,
    state: {
      kind: "unavailable",
      code: "network",
      title: "Challenge unavailable",
      detail: "Couldn’t reach the Agent. Your local comparison is still available.",
    },
  });
}

function useChallengeLifecycle(
  flightRef: React.RefObject<FlightRefs>,
  retentionKey: string | null,
  reviewDeadline: number | null,
  setRecord: React.Dispatch<React.SetStateAction<ChallengeRecord>>,
  setNowTick: React.Dispatch<React.SetStateAction<number>>,
): void {
  useEffect(() => {
    abortFlight(flightRef.current);
    setRecord((prev) =>
      prev.state.kind === "idle" && prev.key === retentionKey ? prev : { key: retentionKey, state: { kind: "idle" } },
    );
  }, [flightRef, retentionKey, setRecord]);

  useEffect(() => {
    const onVisibility = () => {
      if (document.hidden) {
        abortFlight(flightRef.current);
        setRecord({ key: retentionKey, state: { kind: "idle" } });
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [flightRef, retentionKey, setRecord]);

  useEffect(() => () => abortFlight(flightRef.current), [flightRef]);

  useEffect(() => {
    if (reviewDeadline === null) return;
    const delay = Math.min(2_147_483_647, Math.max(0, reviewDeadline - Date.now()));
    const timer = setTimeout(() => setNowTick((t) => t + 1), delay);
    return () => clearTimeout(timer);
  }, [reviewDeadline, setNowTick]);
}

function useChallengeSession(
  discovery: DiscoveryState,
  comparison: ComparisonState,
  availability: ChallengeAvailability | null,
) {
  const [nowTick, setNowTick] = useState(0);
  const nowMs = Date.now();
  const binding = useMemo(
    () => bindChallenge(discovery, comparison, availability, nowMs),
    [discovery, comparison, availability, nowTick],
  );
  const retentionKey = useMemo(() => retentionKeyFor(binding), [binding]);
  const currentRefKey = useMemo(() => refKeyFor(binding), [binding]);
  const [record, setRecord] = useState<ChallengeRecord>({ key: null, state: { kind: "idle" } });
  const [disabledKeys, setDisabledKeys] = useState<ReadonlySet<string>>(() => new Set());
  const [rejectedRefKey, setRejectedRefKey] = useState<string | null>(null);
  const actionRef = useRef<HTMLButtonElement | null>(null);
  const flightRef = useRef<FlightRefs>({ controller: null, timer: null, generation: 0, inFlight: false });

  const effectiveState = useMemo<ChallengeState>(() => {
    if (!binding || record.key !== retentionKey) return { kind: "idle" };
    if (binding.expiresAtMs !== null && nowMs >= binding.expiresAtMs) return { kind: "idle" };
    if (record.state.kind === "reviewed" && nowMs >= record.state.view.validUntilMs) return { kind: "idle" };
    return record.state;
  }, [binding, record, retentionKey, nowMs]);

  const reviewDeadline = effectiveState.kind === "reviewed"
    ? Math.min(effectiveState.view.validUntilMs, binding?.expiresAtMs ?? Infinity)
    : binding?.expiresAtMs ?? null;
  useChallengeLifecycle(flightRef, retentionKey, reviewDeadline, setRecord, setNowTick);

  const capabilityDisabled = Boolean(binding && disabledKeys.has(binding.capabilityKey));
  const awaitingFreshRefs = Boolean(currentRefKey && rejectedRefKey === currentRefKey);
  const canChallenge = Boolean(binding && (binding.expiresAtMs === null || nowMs < binding.expiresAtMs)
    && !capabilityDisabled && !awaitingFreshRefs && effectiveState.kind === "idle");
  return { binding, retentionKey, currentRefKey, effectiveState, canChallenge,
    actionRef, flightRef, setRecord, setDisabledKeys, setRejectedRefKey };
}

function useChallengeStart(session: ReturnType<typeof useChallengeSession>) {
  const { binding, retentionKey, currentRefKey, canChallenge, flightRef,
    setRecord, setDisabledKeys, setRejectedRefKey } = session;
  return useCallback(() => {
    const flight = flightRef.current;
    if (document.hidden || flight.inFlight || !binding || !canChallenge) return;
    if (binding.expiresAtMs !== null && binding.expiresAtMs <= Date.now()) return;
    abortFlight(flight);
    const gen = flight.generation;
    const requestId = crypto.randomUUID();
    const controller = new AbortController();
    flight.inFlight = true;
    flight.controller = controller;
    setRecord({ key: retentionKey, state: { kind: "pending", requestId } });
    flight.timer = setTimeout(() => {
      if (gen !== flight.generation) return;
      abortFlight(flight);
      setRecord({
        key: retentionKey,
        state: {
          kind: "unavailable",
          code: "timeout",
          title: "Challenge timed out",
          detail: "The review took too long. Local comparison evidence remains available.",
        },
      });
    }, CLIENT_TIMEOUT_MS);
    const onDisabled = (capKey: string) => setDisabledKeys((prev) => new Set(prev).add(capKey));
    agentApi.challengeComparison(toChallengeRequest(binding, requestId), controller.signal).then(
      (reply) => settleReply(flight, gen, controller.signal, reply, binding, requestId, retentionKey, currentRefKey, setRecord, onDisabled, setRejectedRefKey),
      () => settleError(flight, gen, controller.signal, retentionKey, setRecord),
    );
  }, [binding, canChallenge, retentionKey, currentRefKey, flightRef, setRecord, setDisabledKeys, setRejectedRefKey]);
}

export function useSetupChallenge(
  discovery: DiscoveryState,
  comparison: ComparisonState,
  availability: ChallengeAvailability | null,
): ChallengeControl {
  const session = useChallengeSession(discovery, comparison, availability);
  const { binding, retentionKey, effectiveState, canChallenge, actionRef, flightRef, setRecord } = session;
  const start = useChallengeStart(session);
  const focusAction = useCallback(() => {
    requestAnimationFrame(() => {
      if (actionRef.current && document.contains(actionRef.current)) actionRef.current.focus();
    });
  }, [actionRef]);

  const cancel = useCallback(() => {
    abortFlight(flightRef.current);
    setRecord({ key: retentionKey, state: { kind: "idle" } });
    focusAction();
  }, [retentionKey, focusAction, flightRef, setRecord]);

  const dismiss = useCallback(() => {
    setRecord({ key: retentionKey, state: { kind: "idle" } });
    focusAction();
  }, [retentionKey, focusAction, setRecord]);

  const reviewed = effectiveState.kind === "reviewed";
  return {
    state: effectiveState,
    canChallenge,
    selectedSymbol: binding?.candidates[0]?.symbol ?? null,
    reviewed,
    highlights: reviewed ? effectiveState.view.highlights : [],
    announcement: useMemo(() => buildAnnouncement(effectiveState), [effectiveState]),
    start,
    cancel,
    dismiss,
    actionRef,
  };
}
