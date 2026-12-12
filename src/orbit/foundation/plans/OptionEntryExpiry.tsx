import { useId, useState } from "react";

type Mode = "none" | "close" | "custom";

export function nextSessionCloseInfo(now = new Date()): { iso: string; isToday: boolean } {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      year: "numeric", month: "2-digit", day: "2-digit",
      weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(now).map((part) => [part.type, part.value]),
  );
  const weekday = parts.weekday;
  const minutes = Number(parts.hour) * 60 + Number(parts.minute);
  const isToday = weekday !== "Sat" && weekday !== "Sun" && minutes < 16 * 60;

  let target = new Date(Date.UTC(Number(parts.year), Number(parts.month) - 1, Number(parts.day), 16, 0, 0));
  if (!isToday) {
    const addDays = weekday === "Fri" ? 3 : weekday === "Sat" ? 2 : 1;
    target = new Date(target.getTime() + addDays * 86_400_000);
  }
  const dateStr = target.toISOString().slice(0, 10);
  const utc = Date.parse(`${dateStr}T16:00:00Z`);
  const etHour = Number(new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", hour: "2-digit", hourCycle: "h23",
  }).format(new Date(utc)));
  const offsetHours = 16 - etHour;
  return {
    iso: new Date(utc + offsetHours * 3_600_000).toISOString().replace(/\.\d{3}Z$/, "Z"),
    isToday,
  };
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
  const nextClose = nextSessionCloseInfo();
  const mode: Mode = customOpen ? "custom" : !value ? "none" : value === nextClose.iso ? "close" : "custom";

  function selectMode(next: Mode) {
    if (next === "none") { setCustomOpen(false); onChange(null); return; }
    const fresh = nextSessionCloseInfo();
    if (next === "close") { setCustomOpen(false); onChange(fresh.iso); return; }
    setCustomOpen(true);
    if (!value) onChange(fresh.iso);
  }

  return <div className="option-expiry-control">
    <span className="option-field-label" id={id}>Entry order expiry (optional)</span>
    <div className="option-expiry-modes" role="group" aria-labelledby={id}>
      <button type="button" aria-pressed={mode === "none"} onClick={() => selectMode("none")}>No expiry</button>
      <button type="button" aria-pressed={mode === "close"} onClick={() => selectMode("close")}>
        {nextClose.isToday ? "Today 4:00 PM ET" : "Next close (4:00 PM ET)"}
      </button>
      <button type="button" aria-pressed={mode === "custom"} onClick={() => selectMode("custom")}>Custom</button>
    </div>
    {mode === "custom" && <label className="option-expiry-custom">
      <span>Cancel unfilled entry at (local time)</span>
      <input type="datetime-local" aria-label="Entry expiry date and time" value={isoToLocalInput(value)}
        onChange={(event) => onChange(localInputToIso(event.target.value))} />
    </label>}
  </div>;
}
