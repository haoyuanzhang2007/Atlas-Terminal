"use client";
import { ui } from "./language";
import { ArrowUpRight, Image as ImageIcon } from "lucide-react";
import { useMemo } from "react";
import { agenda, relativeTime, weight, when } from "./event-timeline";
import { beijingDateTime } from "./time";
import { base, type EventItem } from "./types";
import { positionLabel, tradeType } from "./trader-notes";
import { eventContracts, shortBasis, postBasis } from "./x-contracts";
import { arrival, publisher } from "./wire-arrival";
import { NewsGradeTag } from "./news-review";

export const sourceName: Record<string, string> = {
  Official: "公告",
  Calendar: "日历",
  News: "新闻",
  X: "X",
};
export function byline(e: EventItem) {
  return publisher(e);
}
export function scoreText(e: EventItem) {
  return e.ai
    ? (e.source === "X" ? ui("跟踪 ") : "AI ") + e.ai.score + "/5"
    : e.ai_pending
      ? "待评级"
      : e.ai_archived
        ? "旧版未评"
        : e.importance != null
          ? ui("关注 ") + weight(e) + "/5"
          : "未评级";
}
function Highlight({ text, term }: { text: string; term: string }) {
  const start = text.toLowerCase().indexOf(term.toLowerCase());
  if (start < 0 || !term) return <>{text}</>;
  return (
    <>
      {text.slice(0, start)}
      <mark>{text.slice(start, start + term.length)}</mark>
      {text.slice(start + term.length)}
    </>
  );
}
export function WireRow({
  event: e,
  selected,
  clock,
  todayKey,
  pinned,
  select,
  step,
  archive = false,
}: {
  event: EventItem;
  selected: boolean;
  clock: number;
  todayKey?: string;
  pinned?: boolean;
  select: () => void;
  step?: (n: number) => void;
  archive?: boolean;
}) {
  const links = eventContracts(e);
  if (!links.includes(e.symbol) && !["MACRO", "SOCIAL"].includes(e.symbol)) links.push(e.symbol);
  const category = tradeType(e) || (e.source==="News" && e.category!=="新闻" && e.category) || e.ai?.news_kind || e.category || e.topic_label;
  const headline = e.ai?.summary || e.title;
  const effective = when(e);
  const received = archive && e.received ? e.received : effective;
  const full = useMemo(()=>beijingDateTime(received, true),[received]);
  const original = useMemo(()=>archive?beijingDateTime(effective).slice(5):"",[archive,effective]);
  const today = full.slice(0, 10) === (todayKey??beijingDateTime(clock).slice(0, 10));
  const timing = useMemo(()=>arrival(e),[e]);
  const showExcerpt =
    e.match &&
    (!headline.toLowerCase().includes(e.match.term.toLowerCase()) || e.match.field.startsWith("图片"));
  return (
    <article
      className={"news-row " + (selected ? "selected" : "")}
      data-major={weight(e) >= 4}
      data-source={e.source}
    >
      <div className="wire-meta">
        <time title={ui(full) + ui(" 北京时间") + (archive ? "收录" : "")}>
          {today ? full.slice(11) : full.slice(5, 16)}
        </time>
        <span className="source-code">{ui(sourceName[e.source] || e.source)}</span>
        <small>
          {ui(byline(e))}
          {pinned && ui(" · 已定位")}
        </small>
        {agenda(e) ? (
          <small>{ui(relativeTime(effective, clock))}</small>
        ) : timing.late ? (
          <small className="arrived-late" title={timing.title}>
            {ui(timing.delay)}{ui("后收录")}
          </small>
        ) : null}
        <span className="importance" data-high={weight(e) >= 4}>
          {ui(scoreText(e))}
        </span>
      </div>
      <button
        className="event-title"
        aria-pressed={selected}
        onClick={select}
        onKeyDown={(ev) => {
          if (
            !step ||
            ev.altKey ||
            ev.ctrlKey ||
            ev.metaKey ||
            !["ArrowUp", "ArrowDown", "j", "k"].includes(ev.key)
          )
            return;
          ev.preventDefault();
          step(ev.key === "ArrowUp" || ev.key === "k" ? -1 : 1);
        }}
      >
        {e.match ? <Highlight text={headline} term={e.match.term} /> : headline}
      </button>
      {showExcerpt && e.match && (
        <p className="wire-excerpt">
          <b>
            {e.match.field.startsWith("图片") && <ImageIcon size={13} />}
            {ui(e.match.field)}
          </b>
          <Highlight text={e.match.text} term={e.match.term} />
        </p>
      )}
      <div className="wire-links">
        <NewsGradeTag event={e} />
        {category && <small title={e.topic_evidence?ui("标题命中 “")+e.topic_evidence+"”":undefined}>{ui(category)}</small>}
        {e.source==="News" && e.ai?.news_kind && e.ai.news_kind!==category &&
          !["综合消息","已公布"].includes(e.ai.news_kind) && <small>{ui(e.ai.news_kind)}</small>}
        {links.slice(0, 4).map((s) => {
          const dir = e.source === "X" ? positionLabel(e, s)||shortBasis(e,s) : e.ai?.impacts?.[s]?.direction;
          return (
            <small className="wire-impact" key={s} data-dir={dir} title={postBasis(e,s)||undefined}>
              {base(s)} {ui(dir || "")}
            </small>
          );
        })}
        {links.length > 4 && <small>+{links.length - 4}</small>}
        {!!e.reports?.length && (
          <small title={ui("同一原文或相似标题，独立性待核对")}>{e.report_count||e.reports.length} {ui("条报道")}</small>
        )}
        {archive && (
          <small>
            {agenda(e) ? ui("预定") : ui("发布")} {original}
          </small>
        )}
        {e.url && (
          <a href={e.url} rel="noreferrer" target="_blank">
            {ui("原文")}
            <ArrowUpRight size={13} />
          </a>
        )}
      </div>
    </article>
  );
}
