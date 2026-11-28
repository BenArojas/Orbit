import { useRef } from "react";
import { Menu } from "@base-ui/react/menu";
import { Button } from "@ui-sdk/react/button";
import { Ellipsis, Plus } from "lucide-react";

export function PlansHeader({ onNew, onReload, onCheckGuards, checking }: {
  onNew?: () => void;
  onReload: () => void;
  onCheckGuards: () => void;
  checking: boolean;
}) {
  const actions = useRef<HTMLDivElement>(null);
  return <header className="plans-heading">
    <h1>Plans</h1>
    <div className="plans-heading-actions" ref={actions} data-agent-hidden="">
      {onNew && <Button type="button" className="plans-new" onClick={onNew}><Plus aria-hidden="true" size={16} />New plan</Button>}
      <Menu.Root>
        <Menu.Trigger aria-label="Plan actions"><Ellipsis aria-hidden="true" size={19} /></Menu.Trigger>
        <Menu.Portal container={actions}>
          <Menu.Positioner align="end" sideOffset={6} className="plans-menu-positioner">
            <Menu.Popup className="plans-menu">
              <Menu.Item onClick={onReload}>Reload plans</Menu.Item>
              <Menu.Item onClick={onCheckGuards} disabled={checking}>{checking ? "Checking guardrails…" : "Check armed guardrails"}</Menu.Item>
            </Menu.Popup>
          </Menu.Positioner>
        </Menu.Portal>
      </Menu.Root>
    </div>
  </header>;
}
