import type { AgentControl } from "@/types/agentControls";
import type { UIMessage } from "ai";
import type { AgentReply, AgentWorkspace, ProviderSelection } from "./agent";

export interface ChatPair {
  question: string;
  answer: string;
  receipt: string;
}

export interface OrbitChatMetadata {
  includeHistory?: boolean;
  receipt?: string;
  action?: AgentReply["action"];
  status?: AgentReply["status"];
  workspace?: AgentWorkspace;
}

export type OrbitMessage = UIMessage<OrbitChatMetadata>;

export interface OrbitChatRequest {
  connection: ProviderSelection;
  controls?: AgentControl[];
}

export interface DockExchange {
  id: string;
  question: string;
  reply?: AgentReply;
}
