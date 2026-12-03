import { useNavigate } from "react-router-dom";
import { ArrowUpRight, Info, ShieldAlert, Sparkles } from "lucide-react";
import type { GuideCallout, GuideTopic, GuideViewMode } from "@/types/guide";
import { GuideVisual } from "../visuals/GuideVisual";

function CalloutIcon({ tone }: { tone: GuideCallout["tone"] }) {
  if (tone === "safety") return <ShieldAlert size={14} aria-hidden="true" />;
  if (tone === "tip") return <Sparkles size={14} aria-hidden="true" />;
  return <Info size={14} aria-hidden="true" />;
}

function TopicCallouts({ callouts }: { callouts: readonly GuideCallout[] }) {
  return <div className="guide-callouts">
    {callouts.map((callout) => (
      <div key={callout.label} className="guide-callout" data-tone={callout.tone}>
        <div className="guide-callout-title">
          <CalloutIcon tone={callout.tone} />
          <strong>{callout.label}</strong>
        </div>
        <p>{callout.body}</p>
      </div>
    ))}
  </div>;
}

function TopicSteps({ steps, viewMode }: { steps: readonly string[]; viewMode: GuideViewMode }) {
  if (viewMode === "detailed") {
    return <ol className="guide-steps">{steps.map((step) => <li key={step}>{step}</li>)}</ol>;
  }
  return <details className="guide-steps-disclosure">
    <summary>Step-by-step ({steps.length} steps)</summary>
    <ol className="guide-steps">{steps.map((step) => <li key={step}>{step}</li>)}</ol>
  </details>;
}

export function GuideTopicCard({ topic, sectionLabel, viewMode }: {
  topic: GuideTopic;
  sectionLabel: string;
  viewMode: GuideViewMode;
}) {
  const navigate = useNavigate();
  return <article id={`guide-${topic.id}`} className="foundation-card guide-topic">
    <div className="guide-topic-head">
      <div>
        <span className="foundation-badge">{sectionLabel}</span>
        <h3>{topic.title}</h3>
      </div>
      {topic.openIn && (
        <button
          type="button"
          className="guide-open-btn"
          onClick={() => navigate(topic.openIn!.to)}
        >
          <span>{topic.openIn.label}</span>
          <ArrowUpRight size={14} aria-hidden="true" />
        </button>
      )}
    </div>
    <p className="guide-summary">{topic.summary}</p>
    {topic.visual && <GuideVisual id={topic.visual} />}
    <TopicSteps steps={topic.steps} viewMode={viewMode} />
    {topic.callouts && topic.callouts.length > 0 && <TopicCallouts callouts={topic.callouts} />}
    {topic.shortcuts && topic.shortcuts.length > 0 && (
      <div className="guide-topic-shortcuts" aria-label="Topic shortcuts">
        {topic.shortcuts.map((shortcut) => (
          <span key={`${shortcut.scope}-${shortcut.keys.join("-")}`} className="guide-shortcut-pill">
            {shortcut.keys.map((key) => <kbd key={key}>{key}</kbd>)}
            <span>{shortcut.action}</span>
          </span>
        ))}
      </div>
    )}
  </article>;
}
