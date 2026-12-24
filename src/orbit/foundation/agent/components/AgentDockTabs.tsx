import { useRef, type KeyboardEvent } from "react";
import type { AgentDockTab } from "@/types/agentDock";

export interface AgentDockTabsProps {
  activeTab: AgentDockTab;
  onSelectTab: (tab: AgentDockTab) => void;
  auditCount?: number;
  hasAuditTarget: boolean;
  hasBriefResult: boolean;
  briefPending: boolean;
  chatStreaming: boolean;
}

const TAB_ITEMS: readonly { id: AgentDockTab; label: string }[] = [
  { id: "copilot", label: "Co-Pilot" },
  { id: "audit", label: "Rule Audit" },
  { id: "brief", label: "Session Brief" },
];

function TabIndicator({ id, props }: { id: AgentDockTab; props: AgentDockTabsProps }) {
  const { auditCount = 0, hasAuditTarget, hasBriefResult, briefPending, chatStreaming } = props;
  if (id === "copilot" && chatStreaming) return <span className="agent-tab-dot" data-pulse="true" aria-hidden="true" />;
  if (id === "audit" && auditCount > 0) return <span className="agent-tab-badge" aria-label={`${auditCount} findings`}>{auditCount}</span>;
  if (id === "audit" && hasAuditTarget) return <span className="agent-tab-dot" aria-hidden="true" />;
  if (id === "brief" && (briefPending || hasBriefResult)) {
    return <span className="agent-tab-dot" data-pulse={briefPending || undefined} aria-hidden="true" />;
  }
  return null;
}

export function AgentDockTabs(props: AgentDockTabsProps) {
  const { activeTab, onSelectTab } = props;
  const refs = useRef<Partial<Record<AgentDockTab, HTMLButtonElement | null>>>({});

  function moveFocus(nextIndex: number) {
    const item = TAB_ITEMS[(nextIndex + TAB_ITEMS.length) % TAB_ITEMS.length];
    onSelectTab(item.id);
    refs.current[item.id]?.focus();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const jumps: Record<string, number> = {
      ArrowRight: index + 1,
      ArrowLeft: index - 1,
      Home: 0,
      End: TAB_ITEMS.length - 1,
    };
    if (event.key in jumps) {
      event.preventDefault();
      moveFocus(jumps[event.key]);
    }
  }

  return (
    <div className="agent-dock-tabs" role="tablist" aria-label="Agent workspace views" data-agent-hidden="">
      {TAB_ITEMS.map((item, index) => {
        const selected = activeTab === item.id;
        return (
          <button key={item.id} ref={(el) => { refs.current[item.id] = el; }} id={`agent-tab-${item.id}`}
            type="button" role="tab" aria-selected={selected} aria-controls={`agent-panel-${item.id}`}
            tabIndex={selected ? 0 : -1} onClick={() => onSelectTab(item.id)} onKeyDown={(e) => handleKeyDown(e, index)}>
            <span>{item.label}</span>
            <TabIndicator id={item.id} props={props} />
          </button>
        );
      })}
    </div>
  );
}
