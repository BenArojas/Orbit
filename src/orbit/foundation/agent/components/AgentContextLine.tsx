import { controlLabels } from "../domain/agentControls";
import { useRef } from "react";
import { Info } from "lucide-react";
import { Popover } from "@base-ui/react/popover";
import type { useAgentContext } from "../useAgentContext";
import "./agentContext.css";

type Context = ReturnType<typeof useAgentContext>;

function SharingDetails({ context }: { context: Context }) {
  if (context.local) return <p>This draft is checked on your device. No draft details go to the AI.</p>;
  if (!context.provider) return <p>No provider connected. You can still check local evidence.</p>;
  if (context.review) return <>
    <p>{context.ready
      ? `Your question and verified finding categories go to ${context.provider}. Scenario names are replaced with letters.`
      : "Check the current evidence before asking for an explanation."}</p>
    <p>Exact prices, plan sizes, ticker symbols and identifiers stay local unless you type them into your question.</p>
  </>;
  return <>
    <p>{context.provider} receives your message{context.workspace ? " and the ticker shown here" : ""}. No chart or screenshot is attached.</p>
    <p>Positions {context.positions ? "may be shared when available" : "are private"}. Closed trade statistics {context.statistics ? "may be shared when available" : "are private"}.</p>
  </>;
}

export function AgentContextLine({ context, onClear }: { context: Context; onClear?: () => void }) {
  const anchor = useRef<HTMLDivElement>(null);
  return <div className="agent-context-line" ref={anchor} data-agent-hidden="">
    <span>{context.summary}</span>
    {onClear && <button className="agent-reset" type="button" onClick={onClear}>New chat</button>}
    <Popover.Root>
      <Popover.Trigger type="button" aria-label="What is shared with the agent?" title="Context and privacy">
        <Info size={15} aria-hidden="true" />
      </Popover.Trigger>
      <Popover.Portal container={anchor}>
        <Popover.Positioner side="top" align="end" sideOffset={6} className="agent-sharing-position">
          <Popover.Popup className="agent-sharing">
            <Popover.Title>What goes with your question?</Popover.Title>
            <SharingDetails context={context} />
            {context.provider && context.controls && <p>Available controls · {context.controls.map(id => controlLabels[id]).join(" · ")}.
              {" "}Only labels are shared, including applicable editor field names. No field values.</p>}
            {context.symbol && <label><input type="checkbox" checked={!!context.workspace}
              onChange={context.workspace ? context.excludeTicker : context.includeTicker} /> Include the workspace ticker ({context.symbol})</label>}
            {context.eligible ? <>
              <label><input type="checkbox" checked={context.includeHistory}
                onChange={event => context.setRemember(event.target.checked)} /> Include recent exchanges</label>
              <p>Up to six complete exchanges in this chat. Closing Orbit clears them.</p>
              {context.history.map(({ question, answer }, index) => <div key={index}>
                <strong>{question}</strong><p>{answer}</p>
              </div>)}
            </> : <p>Earlier messages aren’t attached.</p>}
            <Popover.Close type="button">Done</Popover.Close>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  </div>;
}
