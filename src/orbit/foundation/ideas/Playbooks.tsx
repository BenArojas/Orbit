import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { analysisKey, errorText, ideasApi, playbookNames, type Playbooks as Settings, type PlaybookId, type Posture } from "./api";
import { PlaybookPresetsBar } from "./PlaybookPresetsBar";
import { QueryReadStatus } from "../components/QueryReadStatus";

const fields: Record<PlaybookId, [string, string, number, number, number][]> = {
  lpb: [["rs", "Minimum published RS percentile", 1, 99, 1], ["zone", "Distance from 8/9-week EMA band (%)", .01, 20, .01]],
  bo: [["base", "Base length (completed days)", 3, 100, 1], ["vol", "Breakout volume / prior average", .01, 20, .01], ["maxStop", "Maximum base range and stop distance (%)", .01, 30, .01], ["volume_days", "Volume average (prior completed days)", 5, 100, 1]],
  bor: [["days", "Retest within (days)", 1, 100, 1], ["near", "Distance from breakout (%)", .01, 20, .01]],
  ath: [["weeks", "New high within (weeks)", 1, 52, 1], ["near", "Distance from old all-time high (%)", .01, 20, .01]],
  orb: [["minutes", "Opening range (minutes)", 5, 60, 5], ["spread", "Maximum spread (cents)", .01, 100, .01]],
};

function Editor({ saved }: { saved: Settings }) {
  const [draft, setDraft] = useState(saved);
  const [message, setMessage] = useState("");
  const client = useQueryClient();
  const save = useMutation({ mutationFn: () => ideasApi.savePlaybooks(draft), onSuccess: async (settings) => {
    client.setQueryData(["ideas", "playbooks"], settings);
    await client.invalidateQueries({ queryKey: analysisKey, refetchType: "all" });
    setMessage("Playbooks saved. Setups re-evaluated with the new rules.");
  } });
  const change = (id: PlaybookId, key: string, value: number | Posture[]) => {
    setMessage(""); setDraft((old) => ({ ...old, [id]: { ...old[id], [key]: value } }));
  };
  return <form onSubmit={(event) => { event.preventDefault(); save.mutate(); }} data-agent-hidden>
    <div className="ideas-row"><h2>Your playbooks</h2><Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save playbooks"}</Button></div>
    <p>The engine checks completed bars. Unknown data never counts as a pass. ATR stop references belong to the later Plans phase.</p>
    <PlaybookPresetsBar currentDraft={draft} onApplied={(next) => { setDraft(next); setMessage("Preset applied."); }} />
    <div className="playbook-grid">{(Object.keys(playbookNames) as PlaybookId[]).map((id) => <fieldset className="foundation-card" key={id}>
      <legend>{playbookNames[id]}</legend>
      <div className="posture-options">{(["healthy", "selective", "defensive"] as Posture[]).map((posture) => <label key={posture}>
        <input type="checkbox" disabled={save.isPending} aria-label={`${playbookNames[id]} in ${posture}`} checked={draft[id].postures.includes(posture)} onChange={(e) => change(id, "postures", e.target.checked ? [...draft[id].postures, posture] : draft[id].postures.filter((p) => p !== posture))} />{posture}</label>)}</div>
      {fields[id].map(([key, label, min, max, step]) => <label key={key}>{label}<input type="number" disabled={save.isPending} aria-label={`${playbookNames[id]}: ${label}`} value={Number.isNaN(draft[id][key]) ? "" : draft[id][key] as number} min={min} max={max} step={step} required onChange={(e) => change(id, key, e.target.valueAsNumber)} /></label>)}
      {id === "orb" && <p>Uses IBKR WSH/news, daily-cached earnings calendar, or verified &gt;=2% opening gaps for catalyst confirmation.</p>}
      {id === "ath" && <p>Requires verified all-time history. A window high is insufficient.</p>}
    </fieldset>)}</div>
    {save.error && <p role="alert">{errorText(save.error)}</p>}<p role="status">{message}</p>
  </form>;
}

export function Playbooks() {
  const query = useQuery({ queryKey: ["ideas", "playbooks"], queryFn: ideasApi.playbooks });
  return <>
    <QueryReadStatus name="playbooks" query={query} />
    {query.data && <Editor saved={query.data} />}
  </>;
}
