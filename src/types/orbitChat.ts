import type { AgentControl } from "@/types/agentControls";
import type { UIMessage, UIMessageChunk } from "ai";
import type { AgentReply, AgentWorkspace, ProviderSelection } from "./agent";
import type { AgentInlineCard, AgentStreamProgress } from "./agentInlineCards";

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

export type OrbitDataParts = {
  card: AgentInlineCard;
  progress: AgentStreamProgress;
};

export type OrbitMessage = UIMessage<OrbitChatMetadata, OrbitDataParts>;
export type OrbitMessageChunk = UIMessageChunk<OrbitChatMetadata, OrbitDataParts>;

export interface OrbitChatRequest {
  connection: ProviderSelection;
  controls?: AgentControl[];
}

export interface DockExchange {
  id: string;
  question: string;
  reply?: AgentReply;
  streamingText?: string;
  cards?: readonly AgentInlineCard[];
}
