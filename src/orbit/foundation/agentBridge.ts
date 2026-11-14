import { createAgent } from "@ui-sdk/react/agent";

// No provider, DOM scraping, transport credential, or browser tools enter this boundary.
export const agentBridge = createAgent({
  allow: ({ component, label, action, confirm }) => !confirm && (
    (component === "button" && ["Ideas", "Plans", "Live", "Review"].includes(label ?? "") && action === "press") ||
    (component === "textarea" && label === "Idea notes" && action === "setValue")
  ),
});
