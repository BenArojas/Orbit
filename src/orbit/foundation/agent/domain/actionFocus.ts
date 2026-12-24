import type { WorkspaceAction } from "@/types/agentActions";

export function actionFocus(action: WorkspaceAction, id: string) {
  const target = document.getElementById(id);
  const workspace = document.getElementById("workspace");
  switch (action) {
    case "showRules": return target?.querySelector<HTMLElement>('[data-review-field="rules"]');
    case "focusTrigger": return target?.querySelector<HTMLElement>("[data-agent-trigger]");
    case "prepareAlert": return target?.querySelector<HTMLElement>('.chart-alert-popup input[name="price"]');
    case "compareSetups": return workspace?.querySelector<HTMLElement>(".setup-comparison-close");
    case "openWatchlists": return workspace?.querySelector<HTMLElement>(".stock-watchlist[open] summary");
    case "editPlan": return workspace?.querySelector<HTMLElement>('[data-review-field="entry"]');
    case "openChart": return workspace?.querySelector<HTMLElement>('[aria-label="Chart timeframe"]');
    case "draftSetupPlan": return workspace?.querySelector<HTMLElement>('[data-review-field="entry"]');
  }
}
