import { AlertTriangle, Info, RotateCw, Sparkles, X } from "lucide-react";
import type { SetupChallengeProps, VerifiedChallengeView } from "@/types/setupChallenge";

function Limitations({ items }: { items?: readonly string[] }) {
  if (!items?.length) return null;
  return (
    <ul className="setup-challenge-limits" aria-label="Challenge limitations">
      {items.map((item) => <li key={item}>{item}</li>)}
    </ul>
  );
}

function Dismiss({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" className="setup-challenge-dismiss" onClick={onClick} aria-label={label}>
      <X aria-hidden="true" size={15} />
    </button>
  );
}

function ReviewedChallengeCard({
  view,
  onDismiss,
}: {
  view: VerifiedChallengeView;
  onDismiss: () => void;
}) {
  return (
    <section className="setup-challenge-card" aria-label="Agent challenge">
      <div className="setup-challenge-card-head">
        <span className="setup-challenge-badge">
          <Sparkles aria-hidden="true" size={14} />
          Agent challenge
        </span>
        <Dismiss label="Dismiss Agent challenge" onClick={onDismiss} />
      </div>
      <h3 className="setup-challenge-title">{view.title}</h3>
      <p className="setup-challenge-body">
        <strong className="setup-challenge-lead">{view.leadText}</strong>{" "}
        {view.detailText}
        {view.counterpointText ? ` ${view.counterpointText}` : ""}
      </p>
      <Limitations items={view.limitations} />
      <p className="setup-challenge-recheck">
        <RotateCw aria-hidden="true" size={13} />
        <span>
          <strong>Recheck</strong> · {view.recheckText}
        </span>
      </p>
    </section>
  );
}

function InlineNotice({
  icon,
  title,
  detail,
  tone,
  limitations,
  onDismiss,
  onRefresh,
}: {
  icon: "sparkles" | "warn" | "info";
  title: string;
  detail: string;
  tone?: "warn" | "muted";
  limitations?: readonly string[];
  onDismiss?: () => void;
  onRefresh?: () => void;
}) {
  const Icon = icon === "sparkles" ? Sparkles : icon === "warn" ? AlertTriangle : Info;
  return (
    <div className="setup-challenge-inline" data-tone={tone}>
      <Icon aria-hidden="true" size={15} className="setup-challenge-inline-icon" />
      <div className="setup-challenge-inline-copy">
        <strong>{title}</strong>
        <p>{detail}</p>
        <Limitations items={limitations} />
      </div>
      <div className="setup-challenge-inline-actions">
        {onRefresh && (
          <button type="button" className="setup-challenge-cancel" onClick={onRefresh}>
            Refresh comparison
          </button>
        )}
        {onDismiss && <Dismiss label="Dismiss challenge notice" onClick={onDismiss} />}
      </div>
    </div>
  );
}

function ChallengeAction({ challenge }: Pick<SetupChallengeProps, "challenge">) {
  const { state, canChallenge, selectedSymbol, start, cancel, actionRef } = challenge;
  if (state.kind === "idle" && canChallenge && selectedSymbol) {
    return (
      <div className="setup-challenge-prompt">
        <span className="setup-challenge-prompt-text">
          What could weaken {selectedSymbol}’s case?
        </span>
        <button
          ref={actionRef}
          type="button"
          className="setup-challenge-trigger"
          onClick={start}
        >
          <Sparkles aria-hidden="true" size={14} />
          Challenge comparison
        </button>
      </div>
    );
  } else if (state.kind === "pending") {
    return (
      <div className="setup-challenge-pending">
        <span className="setup-challenge-pending-text">
          <Sparkles aria-hidden="true" size={14} />
          Checking the comparison…
        </span>
        <button type="button" className="setup-challenge-cancel" onClick={cancel}>
          Cancel
        </button>
      </div>
    );
  }
  return null;
}

function ChallengeBody({ challenge, onRefresh }: SetupChallengeProps) {
  const { state, dismiss } = challenge;
  switch (state.kind) {
    case "idle":
    case "pending":
      return <ChallengeAction challenge={challenge} />;
    case "reviewed":
      return <ReviewedChallengeCard view={state.view} onDismiss={dismiss} />;
    case "abstained":
      return (
        <InlineNotice icon="sparkles" title={state.title} detail={state.detail}
          limitations={state.limitations} onDismiss={dismiss} />
      );
    case "server_changed":
      return (
        <InlineNotice icon="warn" title="Evidence changed" detail={state.detail}
          tone="warn" onRefresh={onRefresh} onDismiss={dismiss} />
      );
    case "unavailable":
    case "disabled":
      return (
        <InlineNotice icon="info" title={state.title} detail={state.detail}
          tone="muted" onDismiss={state.kind === "disabled" ? undefined : dismiss} />
      );
  }
}

export function SetupChallenge(props: SetupChallengeProps) {
  return (
    <>
      <div className="sr-only" role="status" aria-live="polite">
        {props.challenge.announcement}
      </div>
      <ChallengeBody {...props} />
    </>
  );
}
