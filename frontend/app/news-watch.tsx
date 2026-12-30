"use client";

import { ui } from "./language";
import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  CheckCheck,
  Clock3,
  Filter,
  Pause,
  Play,
  Search,
} from "lucide-react";
import { useFeed } from "./data";
import { eventKey } from "./event-timeline";
import { ReadArticle, type LibrarySeed } from "./news-library";
import { labelTime } from "./time";
import type { EventItem } from "./types";
import { WireRow } from "./wire-row";
import "./news-watch.css";

const groups = [
  {
    key: "focus",
    label: "重点新闻",
    priority: "news_focus",
    note: "高重要度、复核后降级与有关联合约的新闻，同一条只计一次。",
  },
  {
    key: "major",
    label: "高重要度",
    priority: "major",
    note: "最终重要度达到 4 或 5 级。历史补评也会列在这里。",
  },
  {
    key: "lowered",
    label: "复核后降级",
    priority: "news_lowered",
    note: "初评达到 4 级后被调低，或因证据不足被限分。可核对复核理由与原文。",
  },
  {
    key: "linked",
    label: "关联合约",
    priority: "linked",
    note: "研判保留了合约关联。方向需逐个标的核对。",
  },
  {
    key: "unclear",
    label: "方向待定",
    priority: "news_unclear",
    note: "至少一份关联合约的影响方向暂不明确。",
  },
  {
    key: "unverified",
    label: "事实待核实",
    priority: "news_unverified",
    note: "新闻中的事实仍需确认，暂按待核实消息跟踪。",
  },
  {
    key: "pending",
    label: "等待评级",
    priority: "pending",
    note: "已收录，等待模型返回研判。",
  },
  {
    key: "all",
    label: "全部新闻",
    priority: "all",
    note: "本时段收录的新闻，包含没有评级的原文。",
  },
] as const;

type Group = (typeof groups)[number];
const allNews = groups.find((g) => g.key === "all")!;
type Page = {
  since: number;
  asof: number;
  limit: number;
  items: EventItem[];
  totals: Record<Group["key"], number>;
};
type Props = {
  clock: number;
  symbol: string;
  jump: (s: string, at: number) => void;
  demo: boolean;
  explore: (q: LibrarySeed) => void;
};
const choices = [6, 24, 72, 168];
function initial() {
  const search = new URLSearchParams(
    typeof location === "undefined" ? "" : location.search,
  );
  const window = Number(search.get("hours"));
  return {
    hours: choices.includes(window) ? window : 24,
    group: groups.find((g) => g.key === search.get("group")) || groups[0],
  };
}
export default function NewsWatch(p: Props) {
  const [config, setConfig] = useState(initial);
  function choose(hours: number, group: Group) {
    const url = new URL(location.href);
    url.searchParams.set("view", "news");
    url.searchParams.set("hours", String(hours));
    url.searchParams.set("group", group.key);
    history.replaceState(null, "", url);
    setConfig({ hours, group });
  }
  return (
    <Desk
      key={config.hours + config.group.key}
      {...p}
      {...config}
      choose={choose}
    />
  );
}

function Desk({
  clock,
  symbol,
  jump,
  demo,
  explore,
  group,
  hours,
  choose,
}: Props & {
  group: Group;
  hours: number;
  choose: (hours: number, group: Group) => void;
}) {
  const { value: live, error } = useFeed<Page>(
    "intelligence/news-watch?hours=" +
      hours +
      "&group=" +
      group.key +
      (demo ? "&demo=true" : ""),
    30000,
  );
  const [frozen, freeze] = useState<Page | null>(null);
  const page = frozen || live;
  const stream = useRef<HTMLElement>(null);
  const [selection, select] = useState("");
  const active =
    page?.items.find((item) => eventKey(item) === selection) || page?.items[0];
  const waiting =
    frozen && live
      ? live.items.filter(
          (n) => !frozen.items.some((o) => eventKey(n) === eventKey(o)),
        ).length
      : 0;
  const total = page?.totals[group.key] || 0;
  function open() {
    if (!page) return;
    explore({
      source: "News",
      since: page.since,
      asof: page.asof,
      range: "custom",
      priority: group.priority,
      newsWatch: { hours, group: group.key },
    });
  }
  function step(index: number) {
    const target = page?.items[index];
    if (!target) return;
    select(eventKey(target));
    stream.current
      ?.querySelectorAll<HTMLButtonElement>(".news-row .event-title")
      [index]?.focus();
  }

  const picked = active ? eventKey(active) : "";
  useEffect(() => {
    // A new top item cannot move an existing selection while it remains on the page.
    if (picked && picked !== selection) select(picked);
  }, [picked, selection]);
  return (
    <div className="event-grid nw-desk">
      <aside className="nw-filters" aria-label={ui("新闻筛选")}>
        <h3>
          <Clock3 size={15} />
          {ui("收录时段")}
        </h3>
        <div className="nw-windows">
          {choices.map((h) => (
            <button
              type="button"
              key={h}
              aria-pressed={hours === h}
              onClick={() => choose(h, group)}
            >
              {h < 48 ? h + ui(" 小时") : h / 24 + ui(" 天")}
            </button>
          ))}
        </div>
        <h3>
          <Filter size={15} />
          {ui("研判结果")}
        </h3>
        <div className="nw-groups">
          {groups.map((g) => (
            <button
              key={g.key}
              type="button"
              aria-pressed={g.key === group.key}
              title={g.note}
              aria-label={ui(g.label)}
              data-group={g.key}
              onClick={() => choose(hours, g)}
            >
              <span>{ui(g.label)}</span>
              <b>{page ? page.totals[g.key].toLocaleString("zh-CN") : "—"}</b>
            </button>
          ))}
        </div>
        <p>{ui("按收录时间倒序。各组可能包含同一条新闻。")}</p>
        <p>{ui("高重要度为最终评级 4–5 分。巨鲸、强平和持仓与量能请在「市场异动」查看。")}</p>
      </aside>
      <section
        className="event-stream nw-stream"
        ref={stream}
        aria-label={ui("新闻跟踪列表")}
      >
        <div className="nw-tool">
          <div>
            <h2>
              {ui(group.label)}{" "}
              {page && <small>{total.toLocaleString("zh-CN")} {ui("条")}</small>}
            </h2>
            <button
              type="button"
              aria-pressed={!!frozen}
              disabled={!page}
              className="nw-hold"
              onClick={() => freeze(frozen ? null : live)}
              title={ui("只暂停本页列表和计数。其他页面与全站提醒保持更新。")}
            >
              {frozen ? (
                <>
                  <Play size={13} />
                  {ui("继续")}{waiting > 0 ? ui(" +" + waiting) : ""}
                </>
              ) : (
                <>
                  <Pause size={13} />
                  {ui("暂停")}
                </>
              )}
            </button>
            <button
              type="button"
              onClick={open}
              disabled={!page}
              title={ui("保留当前时段和筛选条件")}
            >
              <Search size={14} />
              {ui("全库检索")}
            </button>
          </div>
          <p>{group.note}</p>
          {frozen && (
            <span className="nw-state" role="status">
              {ui("已暂停在")} {labelTime(frozen.asof)} {ui("· 不影响全站提醒")}
            </span>
          )}
          {error && (
            <span className="nw-error" role="alert">
              {ui("刷新失败，正在重试")}
              {page ? ui(" · 暂留 ") + labelTime(page.asof) + ui(" 的结果") : ""}
            </span>
          )}
        </div>
        {!page && !error ? (
          <p className="reader-empty">{ui("正在读取新闻和复核记录…")}</p>
        ) : page && !total ? (
          <div className="reader-empty">
            <strong>{ui("本时段暂无")}{ui(group.label)}</strong>
            {page.totals.all > 0 && group.key !== "all" ? (
              <button
                type="button"
                className="reader-primary"
                onClick={() => choose(hours, allNews)}
              >
                {ui("查看本时段全部")} {page.totals.all} {ui("条新闻")}
              </button>
            ) : hours < 168 ? (
              <button
                type="button"
                className="reader-primary"
                onClick={() => choose(168, group)}
              >
                {ui("查看近 7 天")}
              </button>
            ) : null}
          </div>
        ) : (
          page?.items.map((e, i) => (
            <WireRow
              key={eventKey(e)}
              event={e}
              selected={picked === eventKey(e)}
              clock={clock}
              archive
              select={() => select(eventKey(e))}
              step={(n) => step(i + n)}
            />
          ))
        )}
        {page && total > page.limit && (
          <button type="button" className="more-wire" onClick={open}>
            {ui("已显示最近")} {page.limit} {ui("条 · 查看全部")}{" "}
            {total.toLocaleString("zh-CN")} {ui("条")} <ArrowUpRight size={14} />
          </button>
        )}
        {page && total > 0 && (
          <small className="nw-asof">
            <CheckCheck size={14} />
            {labelTime(page.asof)} {ui("北京时间 ·")} {frozen ? ui("暂停中") : ui("已更新")}
          </small>
        )}
      </section>
      {active ? (
        <ReadArticle event={active} key={picked} jump={jump} symbol={symbol} />
      ) : (
        <div className="reader-empty">{ui("选中新闻查看评级、原文与市场反应")}</div>
      )}
    </div>
  );
}
