"use client";

import { ui } from "./language";
import { agenda } from "./event-timeline";
import type { EventItem } from "./types";
import "./arrival-filter.css";

export const bins = [
  { key: "under10", name: "10 秒内", limit: 10_000 },
  { key: "10to60", name: "10 秒至 1 分", limit: 60_000 },
  { key: "1to5", name: "1 至 5 分", limit: 300_000 },
  { key: "late", name: "5 分及以上", limit: Infinity },
];

export const sources = [
  { key: "BlockBeats", name: "律动 BlockBeats", channel: "News" },
  { key: "Moves", name: "市场异动与快报", channel: "News" },
  { key: "Jin10", name: "金十快讯", channel: "News" },
  { key: "Jin10/news", name: "金十资讯", channel: "News" },
  { key: "EquationNews", name: "方程式新闻", channel: "News" },
  { key: "Federal Reserve", name: "美联储公告", channel: "Official" },
  { key: "ECB Press", name: "欧洲央行公告", channel: "Official" },
  { key: "Treasury Auctions", name: "美债拍卖日历", channel: "Calendar" },
  { key: "other", name: "其他来源", channel: "" },
];

export function serviceFor(item: EventItem) {
  if (item.source === "X") return "X";
  if (item.source === "News") {
    if (item.id.startsWith("blockbeats:")) return "BlockBeats";
    if (item.id.startsWith("move:")) return "Moves";
    if (item.id.startsWith("jin10:news:")) return "Jin10/news";
    if (item.id.startsWith("jin10:")) return "Jin10";
    if (item.id.startsWith("equationnews:")) return "EquationNews";
  }
  if (
    item.source === "Official" &&
    (item.author === "Federal Reserve" || item.author === "ECB Press")
  )
    return item.author;
  if (item.source === "Calendar" && item.author === "TreasuryDirect")
    return "Treasury Auctions";
  return "other";
}

export function channelFilter(key: string) {
  const service = sources.find((x) => x.key === key);
  return service
    ? { source: service.channel, feed: key }
    : { source: key, feed: "" };
}

export function matchesLag(e: EventItem, value: string) {
  if (value === "all") return true;
  if (
    agenda(e) ||
    !e.received ||
    !e.published ||
    e.published < 0 ||
    e.received < e.published
  )
    return false;
  const age = e.received - e.published;
  return bins.find((b) => age < b.limit)?.key === value;
}

export function LagFilter({
  value,
  update,
}: {
  value: string;
  update: (v: string) => void;
}) {
  return (
    <label title={ui("从来源标注发布时间到终端收录。筛选时不计预告日程和时间异常的消息。")}>
      {ui("发布至收录")}
      <select value={value} onChange={(e) => update(e.target.value)}>
        <option value="all">{ui("不限时差")}</option>
        {bins.map((b) => (
          <option key={b.key} value={b.key}>
            {ui(b.name)}
          </option>
        ))}
      </select>
    </label>
  );
}
