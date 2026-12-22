import { TickMarkType, type Time } from "lightweight-charts";

const clock = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const session = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric",
});

export function chartTimeLabels(intraday: boolean) {
  const timeFormatter = (time: Time) => {
    if (typeof time !== "number") return String(time);
    if (!intraday) return new Date(time * 1000).toISOString().slice(0, 10);
    return `${session.format(time * 1000)} · ${clock.format(time * 1000)} ET`;
  };
  const tickMarkFormatter = (time: Time, type: TickMarkType) => {
    if (!intraday || typeof time !== "number") return null;
    if (type !== TickMarkType.Time && type !== TickMarkType.TimeWithSeconds) return null;
    return clock.format(time * 1000);
  };
  return { localization: { timeFormatter }, timeScale: { fixLeftEdge: intraday, timeVisible: intraday, tickMarkFormatter } };
}
