import type { ReviewActivityGroup, ReviewActivitySession, ReviewExecution, UnmatchedActivity } from "@/types/review";

const zone = "America/New_York";
const day = new Intl.DateTimeFormat("en-US", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" });
const weekday = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", weekday: "long", month: "long", day: "numeric", year: "numeric" });
const clock = new Intl.DateTimeFormat("en-US", { timeZone: zone, hour: "numeric", minute: "2-digit", second: "2-digit" });
const dateAndTime = new Intl.DateTimeFormat("en-US", { timeZone: zone, month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" });

function sessionDate(at: string | null) {
  if (!at || !Number.isFinite(Date.parse(at))) return "";
  const parts = day.formatToParts(new Date(at));
  const fields = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return `${fields.year}-${fields.month}-${fields.day}`;
}

export function activityTime(at: string | null, full = false) {
  return at && Number.isFinite(Date.parse(at)) ? (full ? dateAndTime : clock).format(new Date(at)) : "Time unavailable";
}

export function activitySessions(items: readonly UnmatchedActivity[]): ReviewActivitySession[] {
  const sessions = new Map<string, Map<number, ReviewActivityGroup>>();
  const timeOf = (row: UnmatchedActivity) => row.kind === "execution" ? row.at : row.observed_to;
  const chronological = [...items].sort((a, b) => (Date.parse(timeOf(a) ?? "") || 0) - (Date.parse(timeOf(b) ?? "") || 0));
  for (const row of chronological) {
    const date = sessionDate(timeOf(row));
    const groups = sessions.get(date) ?? new Map<number, ReviewActivityGroup>();
    const group = groups.get(row.conid) ?? { conid: row.conid, symbol: row.symbol, fills: [], changes: [] };
    group.symbol ??= row.symbol;
    if (row.kind === "execution") group.fills.push(row);
    else group.changes.push(row);
    groups.set(row.conid, group);
    sessions.set(date, groups);
  }
  return [...sessions.entries()].sort(([a], [b]) => b.localeCompare(a)).map(([date, groups]) => ({
    date, label: date ? weekday.format(new Date(`${date}T00:00:00Z`)) : "Session unavailable",
    groups: [...groups.values()].sort((a, b) => (a.symbol ?? String(a.conid)).localeCompare(b.symbol ?? String(b.conid))),
  }));
}

export function fillQuantity(fills: readonly ReviewExecution[], side: "BOT" | "SLD") {
  const parts = fills.filter((fill) => fill.side === side).map((fill) => /^(\d+)(?:\.(\d+))?$/.exec(fill.quantity));
  if (parts.some((part) => part === null)) return null;
  const places = Math.max(0, ...parts.map((part) => part?.[2]?.length ?? 0));
  const total = parts.reduce((sum, part) => sum + BigInt(`${part?.[1] ?? "0"}${(part?.[2] ?? "").padEnd(places, "0")}`), 0n);
  const digits = total.toString().padStart(places + 1, "0");
  const whole = BigInt(digits.slice(0, digits.length - places)).toLocaleString();
  const fraction = places ? digits.slice(-places).replace(/0+$/, "") : "";
  return fraction ? `${whole}.${fraction}` : whole;
}
