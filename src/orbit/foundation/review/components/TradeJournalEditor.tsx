import { useState } from "react";
import { Button } from "@ui-sdk/react/button";
import { QUICK_TAGS, type MarketPosture, type QuickTag, type TradeJournal } from "@/types/review";
import { useSaveTradeJournal } from "../useReview";

const POSTURE_OPTIONS: { value: "" | MarketPosture; label: string }[] = [
  { value: "", label: "Posture: Unrecorded" },
  { value: "healthy", label: "Healthy market" },
  { value: "selective", label: "Selective market" },
  { value: "defensive", label: "Defensive market" },
];

function TagAndPostureRow({ tags, posture, onToggleTag, onPosture }: {
  tags: readonly QuickTag[]; posture: "" | MarketPosture;
  onToggleTag: (tag: QuickTag) => void; onPosture: (val: "" | MarketPosture) => void;
}) {
  return <div className="review-tag-row" role="group" aria-label="Quick setup and mistake tags">
    {QUICK_TAGS.map((tag) => (
      <button key={tag} type="button" className="review-tag-chip" aria-pressed={tags.includes(tag)} onClick={() => onToggleTag(tag)}>
        {tag}
      </button>
    ))}
    <select aria-label="Market posture for trade" className="review-posture-select" value={posture} onChange={(e) => onPosture(e.target.value as "" | MarketPosture)}>
      {POSTURE_OPTIONS.map((opt) => <option key={opt.value} value={opt.value}>{opt.label}</option>)}
    </select>
  </div>;
}

export function TradeJournalEditor({ planId, initial }: { planId: string; initial?: TradeJournal }) {
  const [tags, setTags] = useState<QuickTag[]>(initial?.tags ?? []);
  const [notes, setNotes] = useState(initial?.notes ?? "");
  const [posture, setPosture] = useState<"" | MarketPosture>(initial?.market_posture ?? "");
  const [savedFlag, setSavedFlag] = useState(false);
  const save = useSaveTradeJournal();
  const toggleTag = (tag: QuickTag) => {
    setSavedFlag(false);
    setTags((prev) => prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag]);
  };
  const handleSave = () => save.mutate(
    { planId, body: { tags, notes, market_posture: posture || null } },
    { onSuccess: () => setSavedFlag(true) },
  );

  return <div className="review-journal">
    <TagAndPostureRow tags={tags} posture={posture} onToggleTag={toggleTag} onPosture={(v) => { setSavedFlag(false); setPosture(v); }} />
    <label className="sr-only" htmlFor={`journal-notes-${planId}`}>Post-trade reflection notes</label>
    <textarea id={`journal-notes-${planId}`} className="review-notes-input" rows={2} maxLength={2000}
      placeholder="Add post-trade reflection notes…" value={notes} onChange={(e) => { setSavedFlag(false); setNotes(e.target.value); }} />
    <div className="review-journal-actions">
      <Button type="button" disabled={save.isPending} onClick={handleSave}>{save.isPending ? "Saving…" : "Save journal"}</Button>
      {savedFlag && <span role="status">Saved</span>}
      {save.isError && <span role="alert">Could not save journal.</span>}
    </div>
  </div>;
}
