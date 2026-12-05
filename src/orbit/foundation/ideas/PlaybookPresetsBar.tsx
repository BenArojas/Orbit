import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@ui-sdk/react/button";
import { analysisKey, errorText, ideasApi, type PlaybookPreset, type Playbooks } from "./api";

export function PlaybookPresetsBar({
  currentDraft,
  onApplied,
}: {
  currentDraft: Playbooks;
  onApplied: (next: Playbooks) => void;
}) {
  const client = useQueryClient();
  const [newName, setNewName] = useState("");
  const [statusMsg, setStatusMsg] = useState("");
  const presets = useQuery({
    queryKey: ["ideas", "playbooks", "presets"],
    queryFn: ideasApi.playbookPresets,
    retry: false,
  });

  const clonePreset = useMutation({
    mutationFn: () => ideasApi.createPlaybookPreset({ name: newName.trim(), description: "Custom preset", settings: currentDraft }),
    onSuccess: async (created) => {
      setNewName("");
      setStatusMsg(`Saved preset "${created.name}".`);
      await client.invalidateQueries({ queryKey: ["ideas", "playbooks", "presets"] });
    },
  });

  const activatePreset = useMutation({
    mutationFn: (preset: PlaybookPreset) => ideasApi.activatePlaybookPreset(preset.id),
    onSuccess: async (settings, preset) => {
      onApplied(settings);
      client.setQueryData(["ideas", "playbooks"], settings);
      await client.invalidateQueries({ queryKey: analysisKey, refetchType: "all" });
      setStatusMsg(`Loaded preset "${preset.name}".`);
    },
  });

  const deletePreset = useMutation({
    mutationFn: (id: string) => ideasApi.deletePlaybookPreset(id),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["ideas", "playbooks", "presets"] });
    },
  });

  return (
    <section className="foundation-card playbook-presets" aria-label="Custom playbook presets">
      <div className="playbook-presets-row">
        <strong>Saved parameter presets</strong>
        <div className="playbook-presets-create">
          <input
            type="text"
            aria-label="New preset name"
            placeholder="Clone current settings as…"
            value={newName}
            maxLength={60}
            onChange={(e) => setNewName(e.target.value)}
          />
          <Button
            type="button"
            disabled={newName.trim().length < 2 || clonePreset.isPending}
            onClick={() => clonePreset.mutate()}
          >
            {clonePreset.isPending ? "Saving…" : "Clone & Save"}
          </Button>
        </div>
      </div>
      {presets.data && presets.data.length > 0 && (
        <div className="playbook-presets-list">
          {presets.data.map((preset) => (
            <div key={preset.id} className="playbook-preset-chip">
              <span>{preset.name}</span>
              <Button type="button" disabled={activatePreset.isPending} onClick={() => activatePreset.mutate(preset)}>
                Apply
              </Button>
              <Button
                type="button"
                aria-label={`Delete preset ${preset.name}`}
                disabled={deletePreset.isPending}
                onClick={() => deletePreset.mutate(preset.id)}
              >
                Delete
              </Button>
            </div>
          ))}
        </div>
      )}
      {(clonePreset.error || activatePreset.error) && (
        <p role="alert">{errorText(clonePreset.error ?? activatePreset.error)}</p>
      )}
      {statusMsg && <p role="status">{statusMsg}</p>}
    </section>
  );
}
