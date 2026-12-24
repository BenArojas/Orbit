import { useMutation, useQueryClient } from "@tanstack/react-query";
import { agentApi } from "@/services/agentApi";
import type { ProviderSelection, Screenshot, ThesisInput } from "@/types/agent";
import type { ThesisParseRequest } from "@/types/agentThesis";
import { PLANS_KEY } from "../plans/planKeys";

export function thesisFields(notes: string) {
  const symbol = /^\s*([A-Z][A-Z0-9.]{0,9})(?=\s|$)/.exec(notes)?.[1];
  const risk = /\brisk\s*:?\s*\$(\d+(?:\.\d{1,2})?)(?=[\s,;.!?]|$)/i.exec(notes)?.[1];
  return { symbol, risk };
}

export async function readScreenshot(file: File): Promise<Screenshot> {
  const mime = file.type;
  if ((mime !== "image/png" && mime !== "image/jpeg") || file.size > 3_000_000) {
    throw new Error("Choose a PNG or JPEG under 3 MB.");
  }
  const image = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] ?? "");
    reader.onerror = () => reject(new Error("The screenshot could not be read."));
    reader.readAsDataURL(file);
  });
  return { mime, image };
}

export function useThesis() {
  const client = useQueryClient();
  const inspect = useMutation({
    mutationFn: async ({ symbol, file, connection }: { symbol: string; file: File; connection: ProviderSelection }) =>
      agentApi.inspect(symbol, await readScreenshot(file), connection),
  });
  const parse = useMutation({ mutationFn: (body: ThesisParseRequest) => agentApi.parseThesis(body) });
  const propose = useMutation({ mutationFn: (input: ThesisInput) => agentApi.propose(input) });
  const accept = useMutation({
    mutationFn: (id: string) => agentApi.accept(id),
    onSuccess: () => client.invalidateQueries({ queryKey: PLANS_KEY }),
  });
  return { inspect, parse, propose, accept };
}
