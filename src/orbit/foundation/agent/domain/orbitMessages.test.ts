import { expect, it } from "vitest";
import type { OrbitMessage } from "@/types/orbitChat";
import { chatHistory } from "./orbitMessages";

const workspace = { symbol: "AMD" };
function pair(id: number, answer = "Earlier"): OrbitMessage[] {
  return [
    { id: "q" + id, role: "user", parts: [{ type: "text", text: String(id) }], metadata: { workspace, includeHistory: true } },
    { id: "a" + id, role: "assistant", parts: [{ type: "text", text: answer }], metadata: { status: "answered", receipt: "a".repeat(64) } },
  ];
}

it("keeps only the newest complete pairs in chronological order under both limits", () => {
  const many = Array.from({ length: 8 }, (_, i) => pair(i)).flat();
  expect(chatHistory(many, workspace).map(p => p.question)).toEqual(["2", "3", "4", "5", "6", "7"]);
  expect(chatHistory([...many, ...pair(8, "é".repeat(1500))], workspace)).toEqual([]);
  expect(chatHistory(many, { symbol: "NVDA" })).toEqual([]);
});

it("stops at ticker changes, disabled turns, missing receipts, and unsuccessful turns", () => {
  for (const metadata of [{ workspace: { symbol: "MSFT" } }, { includeHistory: false }, { status: "blocked" as const },
    { status: "unavailable" as const }, { receipt: undefined }]) {
    const gap = pair(1);
    const item = gap["workspace" in metadata || "includeHistory" in metadata ? 0 : 1];
    item.metadata = { ...item.metadata, ...metadata };
    const history = chatHistory([...pair(0), ...gap, ...pair(2)], workspace);
    expect(history.map(p => p.question)).toEqual(["2"]);
  }
});
