import { language } from "./language";
import {fmt,type EventItem} from "./types";

export function eventMove(value:number | null | undefined, percent=true) {
  if(value==null||!Number.isFinite(value))return "—";
  const unit=percent?"%":"";
  const magnitude=Math.abs(value);
  if(magnitude<1e-10)return "0.00"+unit;
  if(magnitude<0.0001)return (value<0?"−":"+")+"<0.0001"+unit;
  const digits=magnitude<0.001?4:magnitude<0.01?3:2;
  return (value>0?"+":"")+fmt(value,digits)+unit;
}

export const eventKey = (e: EventItem) => e.source + "/" + e.id;
export const weight = (e: EventItem) => e.ai?.score ?? e.importance ?? 0;
export const attentionScore = 3;
export const highAttention = (e: EventItem) => weight(e) >= attentionScore;
export const agenda = (e: EventItem) => e.scheduled != null || e.source === "Calendar";
export const when = (e: EventItem) => e.scheduled ?? e.published;

export function orderEvents(rows: EventItem[], clock: number, priority = false, arrival = false) {
  // Upcoming auctions have a future event time, even if announced days ago.
  // Never let them displace published headlines in the live feed.
  return rows.slice().sort((a, b) => {
    if (agenda(a) !== agenda(b)) return agenda(a) ? 1 : -1;
    if (agenda(a)) {
      const future = when(a) > clock;
      if (future !== when(b) > clock) return future ? -1 : 1;
      if (future) return when(a) - when(b);
    } else if (arrival) {
      const delta = (b.received ?? b.published) - (a.received ?? a.published);
      if (delta) return delta;
    }
    return (
      (priority ? weight(b) - weight(a) : 0) || when(b) - when(a) || eventKey(a).localeCompare(eventKey(b))
    );
  });
}

export function groupedEvents(rows: EventItem[], preferred = "") {
  const seen = new Set<string>();
  const choice = preferred && rows.find((e) => eventKey(e) === preferred);
  return rows.filter((e) => {
    if (!e.group_id) return true;
    if (choice && e.group_id === choice.group_id) return eventKey(e) === preferred;
    if (seen.has(e.group_id)) return false;
    seen.add(e.group_id);
    return true;
  });
}

export function wireEvents(rows: EventItem[], channel: string, clock: number) {
  if (channel === "刚收录") return groupedEvents(orderEvents(
    rows.filter(e=>!agenda(e) && !!e.received && e.received<=clock+60000), clock, false, true,
  ));
  const ordered = orderEvents(rows, clock);
  if (channel === "日程") return ordered.filter(agenda);
  const recent = groupedEvents(ordered.filter((e) => !agenda(e) && e.published <= clock + 60000));
  const posts = recent.filter((e) => e.source === "X");
  if (channel === "X 订阅") return groupedEvents(ordered.filter((e) => e.source === "X"));
  if (channel === "最新") return recent;
  const day = recent.filter((e) => clock - e.published <= 86400000);
  const major = day.filter((e) => weight(e) >= 4);
  if (channel === "高关注") return day.filter(highAttention);
  // First screen always has the newest item, a recent important update
  // and a recent subscription. Don't let stale official releases dominate.
  const focus = [
    recent[0],
    major.find(e=>e.source==="Official" || weight(e)===5 || Object.keys(e.ai?.links || {}).length>0) || major[0],
    posts.find((e) => clock - e.published <= 43200000),
    ...day.filter(highAttention).slice(0, 3),
    ...day,
    ...recent,
  ];
  return Array.from(new Set(focus.filter((e): e is EventItem => e !== undefined)));
}

export function relativeTime(at: number, clock: number) {
  const diff = Math.ceil((at - clock) / 60000);
  if (language() === "en") {
    if (diff <= 0) return "Due";
    if (diff < 60) return "In " + diff + "m";
    const hours = Math.floor(diff / 60);
    if (hours < 24) return "In " + hours + "h" + (diff % 60 ? " " + diff % 60 + "m" : "");
    return "In " + Math.floor(hours / 24) + "d" + (hours % 24 ? " " + hours % 24 + "h" : "");
  }
  if (diff <= 0) return "已到期";
  if (diff < 60) return diff + " 分钟后";
  if (diff < 1440) return Math.floor(diff / 60) + " 小时" + (diff % 60 ? " " + (diff % 60) + " 分" : "") + "后";
  const hours = Math.floor((diff % 1440) / 60);
  return Math.floor(diff / 1440) + " 天" + (hours ? " " + hours + " 小时" : "") + "后";
}
