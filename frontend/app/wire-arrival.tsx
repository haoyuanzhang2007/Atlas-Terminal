"use client";

import { ui } from "./language";
import { ArrowUpRight } from "lucide-react";
import { agenda, eventKey } from "./event-timeline";
import { beijingDateTime, labelTime, wireDuration } from "./time";
import type { EventItem } from "./types";

type WireSource = Pick<EventItem, "source" | "id" | "author">;

export function publisher(item: WireSource) {
  if (item.source === "X" && item.author)
    return "@" + item.author.replace(/^@/, "");
  if (item.source === "News") {
    if (item.id.startsWith("blockbeats:")) return "律动 BlockBeats";
    if (item.id.startsWith("jin10:news:")) return "金十资讯";
    if (item.id.startsWith("jin10:")) return "金十快讯";
  }
  return item.author || item.source;
}

export function arrival(e: EventItem) {
  const lag =
    e.received && !agenda(e) && e.published > 0 && e.received >= e.published
      ? e.received - e.published
      : null;
  return {
    lag,
    late: lag !== null && lag >= 300000,
    title:
      lag !== null
        ? "发布 " +
          beijingDateTime(e.published, true) +
          " · 收录 " +
          beijingDateTime(e.received!, true) +
          " · 相隔 " +
          wireDuration(lag) +
          " · 北京时间"
        : "",
    delay:
      lag === null
        ? ""
        : lag < 60000
          ? wireDuration(lag)
          : lag < 3600000
            ? Math.floor(lag / 60000) + " 分"
            : lag < 86400000
              ? Math.floor(lag / 3600000) + " 小时"
              : Math.floor(lag / 86400000) + " 天",
  };
}

export function ReportOrigin({
  event,
  open,
}: {
  event: EventItem;
  open?: (key: string) => void;
}) {
  const reports = event.reports;
  if (agenda(event) || !reports?.length) return null;
  const first = reports
    .filter((r) => r.received != null && r.received >= r.published)
    .sort((a, b) => a.received! - b.received!)[0];
  if (!first?.received) return null;
  const key = first.source + "/" + first.id;
  const here = key === eventKey(event);
  const difference = event.received ? event.received - first.received : 0;
  return (
    <div className="reported-first">
      <div>
        <strong>{ui("本组最早收录")}</strong>
        <time title={beijingDateTime(first.received, true) + ui(" 北京时间")}>
          {beijingDateTime(first.received, true).slice(5)}
        </time>
      </div>
      <p>
        {publisher(first)}　
        {here
          ? ui("当前报道")
          : difference > 0
            ? ui("早 ") + ui(wireDuration(difference))
            : ui("同批收录")}
      </p>
      {!here && open && (
        <button type="button" onClick={() => open(key)}>
          {ui("查看较早报道")} <ArrowUpRight size={13} />
        </button>
      )}
      <small>
        {event.report_count || reports.length} {ui("条相似报道，来源独立性待核实。")}
      </small>
    </div>
  );
}

export function ReceiptNotice({
  event,
  compare,
}: {
  event: EventItem;
  compare: () => void;
}) {
  const { title, lag, late } = arrival(event);
  if (!late) return null;
  return (
    <div className="late-receipt" title={title}>
      <div>
        <strong>{ui("发布")} {ui(wireDuration(lag))} {ui("后收录")}</strong>
        <span>
          {publisher(event)} · {labelTime(event.published)} {ui("发布")}
        </span>
      </div>
      <button type="button" onClick={compare}>
        {ui("看收录后行情")} <ArrowUpRight size={14} />
      </button>
    </div>
  );
}
