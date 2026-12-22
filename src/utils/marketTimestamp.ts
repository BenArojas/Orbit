const marketClock = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric",
  hour: "numeric", minute: "2-digit", second: "2-digit",
});

export function marketTimestamp(timestamp: number, sessionDate = false): string {
  if (sessionDate && timestamp % 86_400_000 === 0) return new Date(timestamp).toISOString().slice(0, 10);
  return `${marketClock.format(timestamp)} ET`;
}
