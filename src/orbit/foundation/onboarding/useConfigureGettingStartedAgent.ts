import { useRef, useState } from "react";
import { agentApi } from "@/services/agentApi";
import type { AgentStatus, ProviderId } from "@/types/agent";
import { useAgentSettings } from "../agent/useAgentRuntime";

export function useConfigureGettingStartedAgent(status: AgentStatus | undefined, onReady: () => void) {
  const settings = useAgentSettings();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const lock = useRef(false);
  async function connect(provider: ProviderId, key: string) {
    if (!status || lock.current) return;
    lock.current = true;
    setSaving(true);
    setError("");
    try {
      if (key) await agentApi.saveKey(provider, key);
      if (key || status.settings.connection.provider !== provider) {
        await settings.mutateAsync({
          ...status.settings,
          share_positions: false,
          connection: { provider, model: null, custom_images: false, custom_tools: false },
        });
      }
      onReady();
    } catch {
      setError("Orbit couldn’t save the Agent connection. Check the sidecar and try again.");
    } finally {
      lock.current = false;
      setSaving(false);
    }
  }
  return { connect, saving, error };
}
