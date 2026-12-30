"use client";

import { ui } from "./language";
import { ArrowUpRight, ChevronRight, Clock3, Timer } from "lucide-react";
import { useState } from "react";
import { useFeed } from "./data";
import { bins } from "./arrival-filter";
import { beijingDateTime, labelTime, wireDuration as duration } from "./time";

type Stat = { n: number; median: number | null; p95: number | null };
const parts = {
  decision_ms: "初筛",
  importance_ms: "重要性判断",
  impact_ms: "合约影响",
  verification_ms: "独立复核",
  photos_ms: "获取图片",
  post_ms: "原帖解读",
};
type Part = keyof typeof parts;
type Retrieval<T> = Partial<
  Record<"request" | "ingest" | "interval" | "absent", T>
>;
const steps = Object.keys(parts) as Part[];
type Feed = {
  id: string;
  source: string;
  label: string;
  state: "healthy" | "degraded" | "stale" | "unknown";
  success: number | null;
  count: number;
  last: number | null;
  ingress: Stat;
  distribution: number[];
  review: Stat;
  queue: Stat;
  model: Stat;
  stages?: Partial<Record<Part, Stat>>;
  fetch?: Retrieval<Stat>;
  limited?: boolean;
  budget?: {
    calls: number;
    limit: number;
    interval: number;
    next: number | null;
    last_gap: number | null;
  };
  delivered: Stat;
  unconfirmed: number;
  late: number;
  invalid: number;
  pending: number;
  scheduled: number;
  recent: {
    source: string;
    id: string;
    title: string;
    published: number;
    received: number;
    scheduled: number | null;
    ingress: number | null;
    review: number | null;
    delivered: number | null;
    stages?: Partial<Record<Part, number>>;
    fetch?: Retrieval<number>;
  }[];
};
type Report = { at: number; hours: number; x_gaps: number; feeds: Feed[] };
type Props = { showStory: (key: string) => void; demo: boolean;
  inspect:(id:string,label:string,hours:number,at:number,lag:string)=>void;
};
const labels = bins.map(b=>b.name);
const stateName = {
  healthy: "正常",
  degraded: "异常",
  stale: "已超时",
  unknown: "未确认",
};
const delayedFeed = (r: Feed) =>
  r.source !== "Calendar" && r.ingress.n >= 5 && r.late / r.ingress.n >= 0.8;
const titles = [
  "小于 10 秒",
  "10 秒至不足 1 分钟",
  "1 分钟至不足 5 分钟",
  "5 分钟及以上",
];
const when = (t: number | null, at: number) =>
  t == null
    ? "—"
    : beijingDateTime(t).slice(0, 10) === beijingDateTime(at).slice(0, 10)
      ? labelTime(t)
      : beijingDateTime(t).slice(5);
function Interval({
  value,
  accent = false,
  empty = "—",
}: {
  value: Stat;
  accent?: boolean;
  empty?: string;
}) {
  return (
    <td
      className="wire-interval"
      data-slow={accent && (value.median ?? 0) >= 300000}
      title={
        value.n
          ? value.n + ui(" 条有效样本，P95 为 ") + ui(duration(value.p95))
          : ui("暂无适用样本")
      }
    >
      {value.n ? (
        <>
          <b>{ui(duration(value.median))}</b>
          <small>{ui(duration(value.p95))}</small>
        </>
      ) : (
        <span>{ui(empty)}</span>
      )}
    </td>
  );
}
function AfterReceipt({ feed: r }: { feed: Feed }) {
  const rows: [string, Stat, boolean?][] = [
    ["排队", r.queue],
    ["处理合计", r.model],
  ];
  for (const key of steps) {
    const step = r.stages?.[key];
    if (step?.n) rows.push([parts[key], step, true]);
  }
  rows.push(["研判完成", r.review], ["Telegram 回执", r.delivered]);
  return (
    <section className="wt-stages">
      <div>
        <h3>{ui("收录后的处理")}</h3>
        <small>{r.pending ? r.pending + ui(" 条待分析") : ui("耗时分布")}</small>
      </div>
      <div className="wt-times" role="table" aria-label={ui("收录后的各阶段耗时")}>
        <div role="row">
          {["阶段", "中位", "P95", "样本"].map((h) => (
            <span role="columnheader" key={h}>
              {ui(h)}
            </span>
          ))}
        </div>
        {rows.map(([name, stat, part]) => (
          <div role="row" key={name} data-detail={!!part}>
            <span role="rowheader">{name}</span>
            <span role="cell">{ui(duration(stat.median))}</span>
            <span role="cell">{ui(duration(stat.p95))}</span>
            <span role="cell">{stat.n ? stat.n + ui(" 条") : "—"}</span>
          </div>
        ))}
      </div>
      {rows.length > 4 && (
        <p>{ui("缩进项属于处理耗时。只统计经过该步骤并记录用时的消息。")}</p>
      )}
    </section>
  );
}
function BeforeReceipt({ feed }: { feed: Feed }) {
  const f = feed.fetch;
  if (!f?.request?.n || !f.ingest) return null;
  const known = f.interval?.n || 0;
  const count = f.absent?.n || 0;
  const rows = [
    ["相邻返回间隔", f.interval],
    ["请求与解析", f.request],
    ["解析至收录", f.ingest],
  ] as const;
  return (
    <section>
      <div>
        <h3>{ui("来源首页记录")}</h3>
        <small>{f.request.n} {ui("条实测")}</small>
      </div>
      {count > 0 && (
        <p className="wt-absence">
          {ui("可比较的")} {known} {ui("条里，")}{count}{" "}
          {ui("条在上次返回时已过标注发布时间，但当时首页尚未出现。 上次返回时距发布中位")} {ui(duration(f.absent!.median))}。
        </p>
      )}
      <div className="wt-times" role="table" aria-label={ui("收录前的各阶段耗时")}>
        <div role="row">
          {["阶段", "中位", "P95", "样本"].map((h) => (
            <span key={h} role="columnheader">
              {ui(h)}
            </span>
          ))}
        </div>
        {rows.map(([label, stat]) =>
          stat?.n ? (
            <div role="row" data-detail="false" key={label}>
              <span role="rowheader">{ui(label)}</span>
              <span role="cell">{ui(duration(stat.median))}</span>
              <span role="cell">{ui(duration(stat.p95))}</span>
              <span role="cell">{stat.n}</span>
            </div>
          ) : null,
        )}
      </div>
      <p>
        {ui("按消息计数，同批可有多条。仅记录终端读到的首页，无法确定来源首次上线的时刻。")}
      </p>
    </section>
  );
}
function RequestBudget({ usage, at }: {
  usage: NonNullable<Feed["budget"]>;
  at: number;
}) {
  const left = Math.max(0, usage.limit - usage.calls);
  return (
    <section className="wt-quota" aria-label={ui("律动请求用量")}>
      <div>
        <b>{ui("每")} {usage.interval / 60} {ui("分钟")}</b>
        <span>{!left ? ui("已暂停请求") : usage.next && usage.next > at
          ? ui("下次预计 ") + beijingDateTime(usage.next, true).slice(5)
          : ui("等待下次请求")}</span>
      </div>
      <div>
        <span>{ui("本站累计请求")}</span>
        <b data-warn={left <= usage.limit * 0.1}>
          {usage.calls.toLocaleString("zh-CN")} / {usage.limit.toLocaleString("zh-CN")} {ui("次")}
        </b>
      </div>
      <progress value={usage.calls} max={usage.limit} aria-label={ui("本站调用上限使用情况")} />
      <small>{ui("失败也计次，达上限暂停。余额以律动账户为准。")}</small>
      {usage.last_gap && (
        <p className="wt-problem">{ui("上次未能衔接历史的时间为")} {beijingDateTime(usage.last_gap,true)}{ui("，更早的快讯可能缺失。")}</p>
      )}
    </section>
  );
}

function SourceDetails({
  row: r,
  showStory,
  browse,
  at,
  gaps,
}: {
  row: Feed;
  at: number;
  gaps: number;
  showStory: Props["showStory"];
  browse: (lag:string)=>void;
}) {
  const timed = r.ingress.n;
  const calendar = r.source === "Calendar";
  return (
    <aside className="wire-detail" aria-label={ui(r.label) + ui("时效详情")}>
      <div className="wt-detail-heading">
        <h2>{ui(r.label)}</h2>
        <span data-state={r.state}>
          {r.limited
            ? ui("接口限流")
            : r.state === "healthy"
              ? r.id === "X"
                ? ui("实时流正常")
                : ui("轮询正常")
              : ui(stateName[r.state])}
        </span>
      </div>
      <p>
        {ui("最近成功")}{" "}
        {r.success ? beijingDateTime(r.success, true).slice(5) : ui("暂无记录")}
        　{ui("最近收录")} {ui(when(r.last, at))}
      </p>
      {r.budget && <RequestBudget usage={r.budget} at={at} />}
      {r.count > 0 && <button className="wt-list-all" type="button" onClick={()=>browse("all")}>
        {ui("查看本时段全部")} {r.count} {ui("条")} <ArrowUpRight size={13}/>
      </button>}
      {r.limited && (
        <p className="wt-problem">
          {ui(r.label)} {r.id==="BlockBeats"?ui("接口限流"):ui("接口返回 429")}{ui("。服务会按限流要求自动重试，期间新消息可能延迟。")}
        </p>
      )}
      {delayedFeed(r) && (
        <p className="wt-problem">
          {ui("本时段")} {r.ingress.n} {ui("条有效消息中，")}{r.late} {ui("条在发布至少 5 分钟后收录。中位相隔")} {ui(duration(r.ingress.median))}
          {ui("。请在详情中对照收录后行情。")}
        </p>
      )}
      {r.id === "X" && gaps > 0 && (
        <p className="wt-problem">
          {ui("有")} {gaps} {ui("段订阅时间待补查，最新记录可能不完整。")}
        </p>
      )}
      {r.unconfirmed > 0 && (
        <p className="wt-problem">
          {ui("有")} {r.unconfirmed} {ui("条推送失败或回执未知，已从回执耗时中排除。")}
        </p>
      )}
      <section className="wt-distribution">
        <div>
          <h3>{calendar ? ui("预告日程") : ui("发布到收录")}</h3>
          <small>{calendar ? r.count + ui(" 条") : timed + ui(" 个有效样本")}</small>
        </div>
        {timed ? (
          <>
            <div
              className="wt-bands"
              role="img"
              aria-label={titles
                .map((v, i) => v + " " + r.distribution[i] + " 条")
                .join("，")}
            >
              {r.distribution.map((n, i) => (
                <i
                  data-bin={i}
                  key={i}
                  style={{ width: (n * 100) / timed + "%" }}
                />
              ))}
            </div>
            <div className="wt-legend">
              {labels.map((s, i) => (
                <button type="button" key={s} title={ui(titles[i])}
                  disabled={!r.distribution[i]}
                  aria-label={ui(s)+ui("收录 · ")+r.distribution[i]+ui(" 条")}
                  onClick={()=>browse(bins[i].key)}>
                  <i data-bin={i} />
                  <span>{ui(s)}</span>
                  <b>{r.distribution[i]}</b>
                </button>
              ))}
            </div>
            {r.late > 0 && !delayedFeed(r) && (
              <p className="wt-problem">
                {r.late} {ui("条在发布至少 5 分钟后收录。查看市场反应时，可按收录后起算。")}
              </p>
            )}
          </>
        ) : (
          <p>
            {calendar
              ? ui("日历提前公布，按预定时间追踪，不参与消息延迟统计。")
              : ui("本时段暂无可比较的发布和收录时间。")}
          </p>
        )}
        {!!r.invalid && <p>{r.invalid} {ui("条发布时钟异常，未计入延迟。")}</p>}
      </section>
      <BeforeReceipt feed={r} />
      {(r.review.n > 0 || r.pending > 0 || r.delivered.n > 0) && (
        <AfterReceipt feed={r} />
      )}
      <section className="wt-samples">
        <div>
          <h3>{ui("最近收录")}</h3>
          <small>{ui("按到达时间 · 北京时间")}</small>
        </div>
        {r.recent.length === 0 && <p>{ui("所选时段内没有新消息。")}</p>}
        {r.recent.map((article) => {
          const key = article.source + "/" + article.id;
          return (
            <button key={key} type="button" onClick={() => showStory(key)}>
              <span>
                <time>{ui(when(article.received, at))}</time>
                {article.scheduled
                  ? ui("预定 ") + beijingDateTime(article.scheduled).slice(5)
                  : article.ingress == null
                    ? ui("时钟待核对")
                    : ui("发布后 ") + ui(duration(article.ingress))}
                <ArrowUpRight size={14} />
              </span>
              <strong>{article.title}</strong>
              {article.fetch?.request != null && (
                <small className="wt-sample-clock">
                  {article.fetch.absent != null && (
                    <b>{ui("发布")} {ui(duration(article.fetch.absent))} {ui("后首页仍未出现")}</b>
                  )}
                  <i>{ui("读取")} {ui(duration(article.fetch.request))}</i>
                  {article.fetch.ingest != null && (
                    <i>{ui("至收录")} {ui(duration(article.fetch.ingest))}</i>
                  )}
                </small>
              )}
              {(article.review != null || article.delivered != null) && (
                <small className="wt-sample-clock">
                  {article.review != null && (
                    <b>{ui("研判")} {ui(duration(article.review))}</b>
                  )}
                  {article.delivered != null && (
                    <b>{ui("回执")} {ui(duration(article.delivered))}</b>
                  )}
                  {steps.map(
                    (k) =>
                      article.stages?.[k] != null && (
                        <i key={k}>
                          {ui(parts[k])} {ui(duration(article.stages[k]))}
                        </i>
                      ),
                  )}
                </small>
              )}
            </button>
          );
        })}
      </section>
    </aside>
  );
}
export default function WireTiming({ showStory, demo, inspect }: Props) {
  const [hours, setHours] = useState(()=>{
    const h=typeof window==="undefined"?24:Number(new URLSearchParams(window.location.search).get("hours"));
    return [1,6,24].includes(h)?h:24;
  });
  const [key, setKey] = useState(() =>
    typeof window === "undefined"
      ? ""
      : new URLSearchParams(window.location.search).get("feed") || "",
  );
  const { value: report, error } = useFeed<Report>(
    "intelligence/timing?hours=" + hours + (demo ? "&demo=true" : ""),
    15000,
  );
  const rows = report?.feeds || [];
  const selected =
    rows.find((r) => r.id === key) ||
    rows.find((r) => r.limited) ||
    rows.find((r) => r.late > 0) ||
    rows.find((r) => r.count > 0) ||
    rows[0];
  const sum = (
    field: "count" | "late" | "pending" | "scheduled" | "unconfirmed",
  ) => rows.reduce((n, r) => n + r[field], 0);
  return (
    <section className="wire-timing">
      <header className="wt-header">
        <h2>
          <Timer size={18} />
          {ui("来源时效")}
        </h2>
        <div className="wt-windows" aria-label={ui("按收录时间统计")}>
          {[1, 6, 24].map((n) => (
            <button
              key={n}
              type="button"
              aria-pressed={n === hours}
              onClick={() => setHours(n)}
            >
              {n} {ui("小时")}
            </button>
          ))}
        </div>
        {report && (
          <>
            <span>
              {ui("已收录")} <b>{sum("count")}</b>
            </span>
            <span>
              {ui("延迟 ≥ 5 分钟")} <b data-alert={sum("late") > 0}>{sum("late")}</b>
            </span>
            <span>
              {ui("待分析")} <b>{sum("pending")}</b>
            </span>
            <time>
              <Clock3 size={13} />
              {labelTime(report.at)} {ui("更新")}
            </time>
          </>
        )}
      </header>
      {!report || !selected ? (
        <div className="empty" role="status">
          {ui(error || "正在核对消息时钟…")}
        </div>
      ) : (
        <div className="wt-layout">
          <div className="wt-list">
            {error && <p role="alert">{ui(error)}{ui("，此处保留上次的统计。")}</p>}
            <table aria-label={ui("来源到达与分析耗时")}>
              <thead>
                <tr>
                  <th>
                    {ui("来源")}<small>{ui("最近成功时间")}</small>
                  </th>
                  <th>
                    {ui("收录")}<small>{ui("条数")}</small>
                  </th>
                  <th>
                    {ui("发布至收录")}<small>{ui("中位 / P95")}</small>
                  </th>
                  <th>
                    {ui("收录至研判")}<small>{ui("中位 / P95")}</small>
                  </th>
                  <th>
                    {ui("Telegram 确认")}<small>{ui("收录起 · 中位 / P95")}</small>
                  </th>
                  <th aria-label={ui("查看详情")} />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr
                    key={r.id}
                    data-selected={selected.id === r.id}
                    onClick={() => setKey(r.id)}
                  >
                    <td>
                      <button
                        type="button"
                        aria-pressed={selected.id === r.id}
                        onClick={(e) => {
                          e.stopPropagation();
                          setKey(r.id);
                        }}
                      >
                        <b>{ui(r.label)}</b>
                        <span
                          data-state={r.state}
                          data-delayed={delayedFeed(r)}
                          title={
                            delayedFeed(r)
                              ? ui("接入") +
                                ui(stateName[r.state]) +
                                ui(" · 至少 8 成样本在发布 5 分钟后收录")
                              : undefined
                          }
                        >
                          {r.limited
                            ? ui("接口限流")
                            : delayedFeed(r) && r.state === "healthy"
                              ? ui("收录偏晚")
                              : ui(stateName[r.state])}{" "}
                          · {ui(when(r.success, report.at))}
                        </span>
                      </button>
                    </td>
                    <td>{r.count}</td>
                    <Interval
                      value={r.ingress}
                      accent
                      empty={r.source === "Calendar" ? "预告" : "—"}
                    />
                    <Interval
                      value={r.review}
                      empty={r.pending ? r.pending + " 条待分析" : "—"}
                    />
                    <Interval value={r.delivered} />
                    <td>
                      <ChevronRight size={16} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="wt-footnotes">
              <p>
                {ui("按服务器收录时间统计。连接正常表示最近检查成功，来源返回的内容仍可能有延迟。点击来源可查看样本。")}
              </p>
              <p>
                {ui("每列上方为中位耗时，下方为 P95，约 95% 的有效样本在此时间内完成。少量样本只供参考。")}
              </p>
              <p>
                {ui("研判只统计新流程。Telegram 统计已确认的 X 与新闻推送，计至接口回执。两列都从收录时算起，无需相加。")}
              </p>
              <p>
                {ui("预告日程和无效时钟不参与发布延迟统计。历史数据缺少分段时间时显示空值。")}
              </p>
            </div>
          </div>
          <SourceDetails
            key={selected.id}
            row={selected}
            showStory={showStory}
            at={report.at}
            gaps={report.x_gaps}
            browse={(lag)=>inspect(selected.id,selected.label,report.hours,report.at,lag)}
          />
        </div>
      )}
    </section>
  );
}
