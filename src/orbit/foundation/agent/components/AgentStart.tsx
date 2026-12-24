import { Link, useLocation } from "react-router-dom";
import { ArrowUpRight } from "lucide-react";
import type { RegisteredReview } from "@/types/agentReview";
import { agentStarters } from "../domain/agentStarters";

export function AgentStart({ target, symbol, connected, pending, unavailable, onOpenSettings, onChoose }: {
  target?: RegisteredReview; symbol?: string; connected: boolean; pending: boolean; unavailable: boolean;
  onOpenSettings?: () => void; onChoose: (question: string) => void;
}) {
  const { pathname } = useLocation();
  if (pending) return <p className="dock-empty">Checking your connection…</p>;
  if (unavailable || !connected) return <p className="dock-empty">
    {unavailable ? "I can’t reach your provider. Check " : "To ask a question, connect a provider in "}
    <Link to="/settings" onClick={onOpenSettings}>Settings</Link>.
  </p>;
  const kind = target && "selection" in target ? target.selection.kind : undefined;
  const { title, questions } = agentStarters(pathname, symbol, kind);
  return <div className="agent-start" role="group" aria-label="Suggested questions">
    <h3>{title}</h3>
    <p>Choose a prompt to edit or write your own.</p>
    <div className="agent-prompt-pills">
      {questions.map(question => <button type="button" key={question} className="agent-prompt-pill" onClick={() => onChoose(question)}>
        {question}<ArrowUpRight size={14} aria-hidden="true" />
      </button>)}
    </div>
  </div>;
}
