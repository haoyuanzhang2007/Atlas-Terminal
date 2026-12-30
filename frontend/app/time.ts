import { ui } from "./language";
// Explicit zone keeps the workstation, server and browser locale independent.
const beijingFormatter = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

export function beijingDateTime(ms: number, seconds = false) {
  if (!Number.isFinite(ms)) return "—";
  const stamp = beijingFormatter.format(ms);
  return seconds ? stamp : stamp.slice(0, 16);
}

export function labelTime(ms: number | null | undefined) {
  return ms != null && Number.isFinite(ms)
    ? beijingDateTime(ms, true).slice(11)
    : "—";
}

export function parseBeijingInput(value: string) {
  return Date.parse(value + "+08:00");
}

export function wireDuration(ms: number | null | undefined) {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return "—";
  if (ms < 1000) return Math.floor(ms) + ui(" 毫秒");
  if (ms < 60000) return Math.floor(ms / 100) / 10 + ui(" 秒");
  if (ms < 3600000) return Math.floor(ms / 60000) + ui(" 分 ") + Math.floor((ms % 60000) / 1000) + ui(" 秒");
  if (ms < 86400000) return Math.floor(ms / 3600000) + ui(" 时 ") + Math.floor((ms % 3600000) / 60000) + ui(" 分");
  return Math.floor(ms / 86400000) + ui(" 天 ") + Math.floor((ms % 86400000) / 3600000) + ui(" 时");
}
