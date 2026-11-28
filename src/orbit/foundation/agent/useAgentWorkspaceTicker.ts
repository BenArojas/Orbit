import { useEffect } from "react";
import { useOutletContext } from "react-router-dom";

export interface AgentWorkspaceContext {
  setAgentTicker: (ticker: string | null) => void;
}

export function useAgentWorkspaceTicker(ticker: string | null) {
  const setAgentTicker = useOutletContext<AgentWorkspaceContext | undefined>()?.setAgentTicker;
  useEffect(() => {
    setAgentTicker?.(ticker);
    return () => setAgentTicker?.(null);
  }, [setAgentTicker, ticker]);
}
