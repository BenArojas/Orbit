import { useId, useState } from "react";

type Mode = "none" | "today" | "custom";

function todayCloseUtcIso(): string {
  const now = new Date();
  const easternDate = new Intl.DateTimeFormat("sv-SE", {
    timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(now);
  // Determine current ET offset (EDT -04:00 or EST -05:00) cleanly via Date parts.
  const utc = Date.parse(`${easternDate}T16:00:00Z`);
  const etHour = Number(new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", hour: "2-digit", hour12: false,
  }).format(new Date(utc)));
  const offsetHours = 16 - etHour;
  return new Date(utc + offsetHours * 3_600_000).toISOString().replace(/\.\d{3}Z$/, "Z");
}

function isoToLocalInput(iso: string | null): string {
  if (!iso) return "";
  const ts = Date.parse(iso);
  if (!Number.isFinite(ts)) return "";
  const d = new Date(ts);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function localInputToIso(localValue: string): string | null {
  if (!localValue) return null;
  const ts = Date.parse(localValue);
  if (!Number.isFinite(ts)) return null;
  return new Date(ts).toISOString().replace(/\.\d{3}Z$/, "Z");
}

export function OptionEntryExpiry({ value, onChange }: {
  value: string | null; onChange: (next: string | null) => void;
}) {
  const [customOpen, setCustomOpen] = useState(false);
  const id = useId();
  const todayIso = todayCloseUtcIso();
  const mode: Mode = customOpen ? "custom" : !value ? "none" : value === todayIso ? "today" : "custom";

  function selectMode(next: Mode) {
    if (next === "none") { setCustomOpen(false); onChange(null); return; }
    if (next === "today") { setCustomOpen(false); onChange(todayCloseUtcIso()); return; }
    setCustomOpen(true);
    if (!value) onChange(todayCloseUtcIso());
  }

  return <div className="option-expiry-control">
    <span className="option-field-label" id={id}>Entry order expiry (optional)</span>
    <div className="option-expiry-modes" role="group" aria-labelledby={id}>
      <button type="button" aria-pressed={mode === "none"} onClick={() => selectMode("none")}>No expiry</button>
      <button type="button" aria-pressed={mode === "today"} onClick={() => selectMode("today")}>Today 4:00 PM ET</button>
      <button type="button" aria-pressed={mode === "custom"} onClick={() => selectMode("custom")}>Custom</button>
    </div>
    {mode === "custom" && <label className="option-expiry-custom">
      <span>Cancel unfilled entry at (local time)</span>
      <input type="datetime-local" aria-label="Entry expiry date and time" value={isoToLocalInput(value)}
        onChange={(event) => onChange(localInputToIso(event.target.value))} />
    </label>}
  </div>;
}
