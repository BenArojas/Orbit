import { useRef, type KeyboardEvent } from "react";
import type { AgentDockTab } from "@/types/agentDock";

export interface AgentDockTabsProps {
  activeTab: AgentDockTab;
  onSelectTab: (tab: AgentDockTab) => void;
  auditCount?: number;
}

const TAB_ITEMS: readonly { id: AgentDockTab; label: string }[] = [
  { id: "copilot", label: "Co-Pilot" },
  { id: "audit", label: "Rule Audit" },
  { id: "brief", label: "Session Brief" },
];

function TabCount({ id, count }: { id: AgentDockTab; count: number }) {
  if (id !== "audit" || count <= 0) return null;
  return <span className="agent-tab-count" aria-label={`${count} findings`}>{count}</span>;
}

export function AgentDockTabs({ activeTab, onSelectTab, auditCount = 0 }: AgentDockTabsProps) {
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
            <TabCount id={item.id} count={auditCount} />
          </button>
        );
      })}
    </div>
  );
}
