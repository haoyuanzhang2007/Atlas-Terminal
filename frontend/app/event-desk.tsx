"use client";
import { ui } from "./language";
import { beijingDateTime } from "./time";
import { symbols } from "./instruments";
import { agenda,eventKey,groupedEvents,orderEvents,relativeTime,attentionScore,highAttention,when,eventMove } from "./event-timeline";
import { useEffect, useRef, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import {ReactionGrid} from "./reaction-grid";
import {BookmarkTools} from "./reader-tools";
import {WireRow} from "./wire-row";
import {LagFilter, matchesLag, sources, serviceFor} from "./arrival-filter";
import { NewsGrades, NewsNotice } from "./news-review";
import {ReportOrigin,ReceiptNotice,publisher} from "./wire-arrival";
import {TraderNotes,tradeType} from "./trader-notes";
import {XContracts,directBasis,eventContracts} from "./x-contracts";
import Accounts from "./accounts";
import { useFeed } from "./data";
import { type EventItem, type Status, base, fmt, pct, states } from "./types";

type Measurement = {
  state: "complete" | "pending" | "missing";
  change?: number;
  volatility?: number;
};
type Distribution = {
  percentile?: number;
  excess?: number;
  n: number;
  mean?: number;
  median?: number;
  q1?: number;
  q3?: number;
};
type Study = {
  symbol: string;
  category: string;
  comparison?:string|null;
  examples?:{at:number;source:string;id:string;title:string}[];
  asof: number;
  regime_ratio: number | null;
  prior_count: number;
  windows: {
    minutes: number;
    before: Measurement;
    after: Measurement;
    history: Distribution;
  }[];
};
const reviewOptions = {
  total: "全部补评",
  major: "高关注",
  linked: "已关联合约",
  disputed: "方向有分歧",
};
type Review = keyof typeof reviewOptions;
const period = (m: number) => (m >= 1440 ? "1日" : m >= 60 ? m / 60 + "小时" : m + "分");

function Measure({ v }: { v: Measurement }) {
  if (v.state !== "complete") return <td className="muted">{v.state === "pending" ? ui("未到期") : ui("缺行情")}</td>;
  return (
    <td>
      <b className={(v.change ?? 0) < 0 ? "neg" : (v.change ?? 0)>0 ? "pos":""}>{eventMove(v.change)}</b>
      <small>{fmt(v.volatility, 3)}%</small>
    </td>
  );
}
export function Reaction({
  event,
  showReport,
  showTrader,
  symbol,
  choose,
  jump,
}: {
  event: EventItem;
  showReport?:(key:string)=>void;
  showTrader?: (post:EventItem)=>void;
  symbol: string;
  choose: (s: string) => void;
  jump: (s: string, t: number) => void;
}) {
  const params = new URLSearchParams({
    source: event.source,
    event_id: event.id,
    symbol,
  });
  const { value, error } = useFeed<Study>("events/study?" + params, 60000);
  const full = useFeed<{
    title: string;
    body?: string;
    quote?: { author?: string; text: string };
    transcripts?: string[];
  }>(
    event.has_detail
      ? "events/detail?" + new URLSearchParams({ source: event.source, event_id: event.id, demo: "true" })
      : null,
    120000,
  );
  const quote = full.value?.quote || event.ai?.quote;
  const reference = event.source === "News" && !eventContracts(event).includes(symbol);
  const overlap = event.source === "X"
    ? Object.entries(event.ai?.links || {}).filter(([s]) => directBasis(event, s))
    : [];
  const [tab, setTab] = useState("市场反应");
  const [fromReceipt, setFromReceipt]=useState(false);
  const [details, setDetails] = useState(false);
  const versions = useFeed<{ seen: number; title: string; scheduled: number | null }[]>(
    details ? "events/versions?" + params : null,
    60000,
  );
  return (
    <aside className="event-analysis">
      <div className="desk-tabs">
        {["市场反应", "跨合约", "同类历史"].map((t) => (
          <button
            key={t}
            aria-pressed={tab === t}
            className={tab === t ? "active" : ""}
            onClick={(e) => { setFromReceipt(false); setTab(t); e.currentTarget.closest(".event-analysis")?.scrollTo(0,0); }}
          >
            {ui(t)}
          </button>
        ))}
        <button type="button" className="event-ai-action" title={ui("将此事件带入行情 AI，不会自动发送")}
          onClick={()=>window.dispatchEvent(new CustomEvent("atlas-event",{
            detail:{source:event.source,id:event.id,symbol}
          }))}>{ui("问行情 AI ↗")}</button>
      </div>
      <BookmarkTools event={event}/>
      {tab==="跨合约"?<ReactionGrid event={event} initialReceipt={fromReceipt} jump={jump} choose={s=>{choose(s);setTab("市场反应")}}/>:<>
      {tab==="市场反应"&&<ReceiptNotice event={event} compare={()=>{setFromReceipt(true);setTab("跨合约")}}/>}
      {tab==="市场反应"&&value&&value.windows.length>0&&<button className="reaction-glance" title={(reference?"该合约仅作市场参照，研判未将其列为关联合约。":"")+ui("从发布所在分钟起，按已收盘分钟线计算。同期涨跌不代表因果。点击查看跨合约对照")} onClick={()=>{setFromReceipt(false);setTab("跨合约")}}>
        <strong>{base(symbol)}<small>{reference?ui("市场参照"):agenda(event)?ui("预定时起"):ui("发布后")}</small></strong>
        {value.windows.filter(w=>[5,15,60].includes(w.minutes)).map(w=><span key={w.minutes}>{ui(period(w.minutes))}
          <b className={w.after.change!=null?w.after.change>0?"pos":w.after.change<0?"neg":"":""}>
            {w.after.state==="complete"?eventMove(w.after.change):w.after.state==="pending"?ui("未到期"):ui("缺行情")}</b></span>)}
        <ArrowUpRight size={14}/>
      </button>}
      {tab==="市场反应" && <NewsGrades event={event} />}
      <NewsNotice event={event} />
      {event.ai?.summary && <p className="news-summary">
        <small>{tradeType(event) || event.ai.news_kind ? ui(tradeType(event) || event.ai.news_kind || "") + " · " : ""}{ui("AI 要点")}</small>
        {event.ai.summary}
      </p>}
      {event.source==="X"&&showTrader&&<button className="xt-open" type="button" onClick={()=>showTrader(event)}>{ui("查看交易员时间线")} <ArrowUpRight size={14}/></button>}
      <XContracts event={event} symbol={symbol} choose={choose} jump={jump}/>
      <TraderNotes event={event} jump={jump}/>
      <ReportOrigin event={event} open={showReport}/>
      {event.ai?.summary_omitted && <small>{ui("摘要未通过原文核对，保留原帖及附图转录。")}</small>}
      {event.ai?.summary_basis && <details className="event-sources">
        <summary>{ui("核对摘要原文")}</summary>
        <p className="event-transcript">{event.ai.summary_basis}</p>
      </details>}
      {event.source === "X" ? (
        <div className="event-original">
          <b>@{event.author} {ui("· 原帖")}</b>
          <p>{full.value?.title || event.title}</p>
        </div>
      ) : event.source==="News" && event.ai?.summary && (full.value?.title||event.title).length>130 ? (
        <details className="event-sources">
          <summary>{ui("展开原始快讯")}</summary>
          <p className="event-transcript">{full.value?.title||event.title}</p>
        </details>
      ) : (
        <h3>{full.value?.title || event.title}</h3>
      )}
      {event.has_detail && !full.value && <small>{ui(full.error || "正在读取原文…")}</small>}
      {full.value?.body && (
        <details className="event-sources">
          <summary>{ui("新闻正文")}</summary>
          <p className="event-transcript">{full.value.body}</p>
        </details>
      )}
      {quote && (
        <blockquote className="event-transcript">
          {ui("引用")}{quote.author && " @" + quote.author}　{quote.text}
        </blockquote>
      )}
      {(full.value?.transcripts || event.ai?.transcripts)?.map((t, i) => (
        <details key={i} className="event-sources">
          <summary>{ui("图片原文")} {i + 1}</summary>
          <p className="event-transcript">{ui(t)}</p>
        </details>
      ))}
      {event.ai && (
        <section className="event-sources" aria-label={ui("AI 事件分析")}>
          <strong>{event.source==="X"?ui("AI 跟踪价值"):ui("AI 重要度")} {event.ai.score}/5</strong>
          <p>{event.ai.reason}</p>
          {!!overlap.length && <details>
            <summary>{ui("查看原帖标的的研判依据 ·")} {overlap.length}</summary>
            {overlap.map(([s, reason]) => <p key={s}><b>{base(s)}</b>　{reason}</p>)}
          </details>}
          {event.source!=="X" && Object.entries(event.ai.links).map(([contract, reason]) => (
            <p key={contract}>
              <button onClick={() => jump(contract, event.published)}>{base(contract)} ↗</button>
              {reason && reason !== event.ai?.reason && ui("　" + reason)}
              {event.ai?.impacts?.[contract] && (
                <small>
                  {event.ai.impact_model ? ui("独立复核") : ui("AI 初判")} · {ui(event.ai.impacts[contract].direction)}　
                  {![reason,event.ai.reason].includes(event.ai.impacts[contract].reason) && event.ai.impacts[contract].reason}
                </small>
              )}
              {event.ai?.evidence?.[contract] && <small>{ui("原文依据 “")}{event.ai.evidence[contract]}”</small>}
              {event.ai?.impacts?.[contract]?.path && (
                <small>{ui("关联路径")}　{ui(event.ai.impacts[contract].path)} · {event.ai.impacts[contract].change}</small>
              )}
              {event.ai?.impacts?.[contract]?.driver && event.ai.impacts[contract].driver !== event.ai?.evidence?.[contract] && (
                <small>{ui("变化依据 “")}{event.ai.impacts[contract].driver}”</small>
              )}
              {event.ai?.impacts?.[contract]?.caveat && (
                <small className="review-caveat">{ui("待核实")}　{event.ai.impacts[contract].caveat}</small>
              )}
            </p>
          ))}
          {!eventContracts(event).length && <p>{ui("未识别到相关合约")}</p>}
          {event.ai.quality && (event.source!=="News" || event.ai.quality.removed!=null || !!event.ai.quality.uncertain) && (
            <small>
              {event.source==="News"?ui("影响核验"):ui("二次核验")}
              {event.source!=="News" && event.ai.quality.scores && ui(" · 两轮评分 ") + event.ai.quality.scores.join(" / ")}
              {event.ai.quality.removed != null && ui(" · 已交叉核对影响")}
              {!!event.ai.quality.removed && ui(" · 排除 ") + event.ai.quality.removed + ui(" 个关联")}
              {!!event.ai.quality.uncertain && ui(" · " + event.ai.quality.uncertain) + ui(" 个方向待证实")}
              {event.source!=="News" && event.ai.quality.capped && ui(" · " + event.ai.quality.capped)}
            </small>
          )}
          <small>
            {event.ai.provider === "codex_chatgpt" && ui("Codex 历史补评 · ")}
            {event.ai.model} {ui("· 评级置信度")} {event.ai.confidence}%{" "}
            {event.ai.impact_model && ui(" · 影响复核 ") + event.ai.impact_model} ·{" "}
            {event.ai.reviewed ? ui("已复核") : ui("未人工复核")}
          </small>
        </section>
      )}
      <dl className="event-facts">
        <div>
          <dt>{event.scheduled ? ui("预定时间") : ui("发布时间")}</dt>
          <dd>{beijingDateTime(event.scheduled || event.published,true)} {ui("北京时间")}</dd>
        </div>
        <div>
          <dt>{ui("收录时间")}</dt>
          <dd>{event.received ? beijingDateTime(event.received,true) + ui(" 北京时间") : "—"}</dd>
        </div>
        <div>
          <dt>{event.source==="X"?ui("发布账号"):ui("发布机构")}</dt>
          <dd>{event.author || event.source}</dd>
        </div>
        <div>
          <dt>{ui("事件分类")}</dt>
          <dd>
            {[...new Set([event.topic_label,event.category].filter(Boolean))].map(label => ui(label || "")).join(" · ") || ui("未分类")}
            {event.topic_evidence&&<small className="topic-match">{ui("标题命中 “")}{event.topic_evidence}”</small>}
          </dd>
        </div>
      </dl>
      <details className="event-sources" open={details} onToggle={(e) => setDetails(e.currentTarget.open)}>
        <summary>{ui("来源与修订 · 关注分")} {event.importance ?? 0}/5</summary>
        <p>{event.importance_reasons?.map(ui).join(" · ") || ui("未命中加分项")}</p>
        <p>{ui("涉及实体")}　{event.entity_labels?.join(" / ") || ui("待识别")}</p>
        <p>
          {ui("关联标的")}　
          {event.related_instruments?.map((s) => s.replace("binance:", "")).join("、") || "无直接合约匹配"}
        </p>
        <p>
          {event.reports?.length
            ? ui("相似报道 ") + (event.report_count||event.reports.length) + ui(" 条 · 按收录时间排列，最多展示前 8 条")
            : ui("当前时间线未发现相似报道")}
        </p>
        {event.reports?.map((r) => (
          <div key={r.source + "/" + r.id}>
            <small>
              {ui(r.match)} · {publisher(r)}{r.received?ui(" · "+beijingDateTime(r.received,true).slice(5))+ui(" 收录"):""}
            </small>{" "}
            {r.url ? (
              <a href={r.url} target="_blank" rel="noreferrer">
                {r.title} ↗
              </a>
            ) : (
              r.title
            )}
          </div>
        ))}
        <p>{ui("已存修订 · 最近 30 个版本")}</p>
        {versions.value?.map((r) => (
          <div key={r.seen}>
            <time>{beijingDateTime(r.seen)} {ui("北京时间")}</time>　{r.title}
            {r.scheduled ? ui(" · 预定 ") + beijingDateTime(r.scheduled) + ui(" 北京时间") : ""}
          </div>
        ))}
        {(!versions.value?.length || versions.error) && (
          <small>{ui(versions.error || (versions.value ? "暂无已存修订" : "读取中"))}</small>
        )}
      </details>
      <div className="study-controls">
        <select aria-label={ui("事件研究合约")} value={symbol} onChange={(e) => choose(e.target.value)}>
          {(["MACRO", "SOCIAL"].includes(event.symbol) ? symbols : [event.symbol]).map((s) => (
            <option key={s} value={s}>
              {base(s)} {ui("/ USDT 永续")}
            </option>
          ))}
        </select>
        <button disabled={!!event.scheduled && event.scheduled>Date.now()} onClick={() => jump(symbol, event.scheduled || event.published)}>
          {event.scheduled && event.scheduled>Date.now()?ui("等待公布"):ui("行情定位")} <ArrowUpRight size={13} />
        </button>
      </div>
      {error && <p role="alert">{ui(error)}</p>}
      {value ? (
        <>
          {tab === "市场反应" && (
            <div className="event-baseline">
              <b>{ui("相对同类历史")}{value.comparison?ui(" · "+value.comparison):""}</b>
              {value.windows.some((w) => w.history.excess != null) ? (
                value.windows
                  .filter((w) => w.history.excess != null)
                  .map((w) => (
                    <div key={w.minutes}>
                      {ui(period(w.minutes))}　{ui("较中位数")} {eventMove(w.history.excess,false)} {ui("个百分点 · 第")}{" "}
                      {w.history.percentile} {ui("百分位 ·")} {w.history.n} {ui("次")}
                    </div>
                  ))
              ) : (
                <p>{value.comparison===null?ui("缺少可比的主体或指标，仅展示本次行情。"):ui("各窗口需要至少 5 次完整历史样本和本次收盘数据。")}</p>
              )}
              {value.comparison!==null&&<small>{ui("仅对照当时已收录的事件，反应强弱无法证明因果。")}</small>}
            </div>
          )}
          <table aria-label={ui(tab)}>
            <thead>
              {tab === "市场反应" ? (
                <tr>
                  <th>{ui("窗口")}</th>
                  <th>{ui("事件前")}</th>
                  <th>{ui("事件后")}</th>
                </tr>
              ) : (
                <tr>
                  <th>{ui("窗口")}</th>
                  <th>{ui("样本")}</th>
                  <th>{ui("均值 / 中位数")}</th>
                  <th>{ui("四分位区间")}</th>
                </tr>
              )}
            </thead>
            <tbody>
              {value.windows.map((w) => (
                <tr key={w.minutes}>
                  <td>{ui(period(w.minutes))}</td>
                  {tab === "市场反应" ? (
                    <>
                      <Measure v={w.before} />
                      <Measure v={w.after} />
                    </>
                  ) : (
                    <>
                      <td>{w.history.n}</td>
                      <td>
                        {pct(w.history.mean ?? null)}
                        <small>{pct(w.history.median ?? null)}</small>
                      </td>
                      <td>{w.history.n ? fmt(w.history.q1) + " … " + fmt(w.history.q3) + "%" : "—"}</td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
          {tab === "市场反应" ? (
            <div className="study-note">
              {ui("每格显示收盘收益和已实现波动率。窗口按事件所在分钟对齐，波动率为分钟对数收益平方和的平方根。")}
              <p>
                {ui("事前 15 分钟相对前 60 分钟波动强度")}　
                {value.regime_ratio == null ? ui("行情不足") : fmt(value.regime_ratio) + "×"}
              </p>
            </div>
          ) : (
            <div className="study-note">
              {value.comparison===null?ui("标题中缺少明确的可比对象。本次不计算历史分位。"):
                <>{value.comparison&&<b>{ui(value.comparison)}　</b>}
                {ui("在同一来源、同一发布者较早的 480 条中，最多取 20 个同类事件分钟。找到")} {value.prior_count} {ui("个。 各窗口仅计入当前事件前已结束且有连续行情的样本。不同样本的时间可能重叠。")}</>}
              {!!value.examples?.length&&<section className="study-examples">
                <strong>{ui("近期候选事件 · 按时间倒序")}</strong>
                {value.examples.map(row=><button type="button" key={row.source+row.id}
                  onClick={()=>showReport?.(row.source+"/"+row.id)} disabled={!showReport}>
                  <time>{beijingDateTime(row.at).slice(5)}</time>
                  <span>{row.title}</span>{showReport&&<ArrowUpRight size={13}/>}
                </button>)}
              </section>}
            </div>
          )}
        </>
      ) : (
        !error && <div className="empty">{ui("正在读取事件窗口")}</div>
      )}
    </>}
    </aside>
  );
}
export default function EventDesk({
  initialSelection,
  showReport,
  showTrader,
  initialFilter,
  clock,
  events,
  status,
  source,
  setSource,
  symbol,
  jump,
  sectionError,
}: {
  initialSelection: string;
  showReport?:(key:string)=>void;
  showTrader?: (post:EventItem)=>void;
  initialFilter: string;
  clock:number;
  events: EventItem[];
  status: Status | null;
  source: string;
  setSource: (s: string) => void;
  symbol: string;
  jump: (s: string, t: number) => void;
  sectionError: string;
}) {
  const [category, setCategory] = useState("全部"),
    [selection, setSelection] = useState(initialSelection),
    [preferred, setPreferred] = useState<{ key: string; symbol: string } | null>(null),
    [filter, setFilter] = useState(initialFilter),
    [grouped, setGrouped] = useState(true);
  const [priority, setPriority] = useState("全部");
  const [newsSource,setNewsSource]=useState("");
  const [lag,setLag]=useState("all");
  const [contract, setContract] = useState("");
  const [order, setOrder] = useState("最新");
  const [paused,setPaused]=useState<EventItem[]|null>(null);
  const feed=paused ?? events;
  const others=paused ? events.filter(e=>!paused.some(item=>eventKey(item)===eventKey(e))).length : 0;
  const nextEvent=orderEvents(feed.filter(e=>agenda(e)&&when(e)>clock),clock)[0];
  const [pinned, setPinned] = useState(initialSelection);
  const sourceState = status?.checks.find((c) => c.component === source)?.state;
  const archive = source === "Archive";
  const [query, setQuery] = useState("");
  const [review, setReview] = useState<Review>("total");
  const [impact, setImpact] = useState("");
  const inBackfill = archive && priority === "历史补评";
  const summary = useFeed<Record<Review, number>>(inBackfill ? "events/backfill?demo=true" : null, 300000);
  const [cursor, setCursor] = useState<{ key: string; pages: { before: number; after_id: string }[] }>({
    key: "",
    pages: [],
  });
  const stream = useRef<HTMLElement>(null);
  useEffect(() => {
    const timeout = setTimeout(() => setQuery(filter.trim()), 300);
    return () => clearTimeout(timeout);
  }, [filter]);
  const rating =
    priority === "高关注"
      ? "major"
      : priority === "历史补评"
        ? "backfill"
        : priority === "已评级"
          ? "rated"
          : "all";
  const archiveParams = new URLSearchParams({ q: query, rating, demo: "true" });
  if (contract) archiveParams.set("symbol", contract);
  if (impact) archiveParams.set("impact", impact);
  if (inBackfill && review !== "total") archiveParams.set("review", review);
  const key = archiveParams.toString();
  const pages = cursor.key === key ? cursor.pages : [];
  const edge = pages.at(-1);
  if (edge) {
    archiveParams.set("before", String(edge.before));
    archiveParams.set("after_id", edge.after_id);
  }
  const archiveFeed = useFeed<{ items: EventItem[]; next?: { before: number; after_id: string } }>(
    archive ? "events/archive?" + archiveParams : null,
    300000,
  );
  const more = archiveFeed.value?.next;
  function pageTo(next: typeof pages) {
    setCursor({ key, pages: next });
    setSelection("");
    setCategory("全部");
    if (stream.current) stream.current.scrollTop = 0;
  }
  // A changed search or filter starts a new cursor, including a return to a previous query.
  useEffect(() => {
    if (!archive) return;
    setCursor({ key, pages: [] });
    setCategory("全部");
    setSelection("");
    if (stream.current) stream.current.scrollTop = 0;
  }, [archive, key]);
  const sourceRows = archive
    ? archiveFeed.value?.items || []
    : feed.filter((e) => (source === "全部" || source === e.source) &&
        (source!=="News" || !newsSource || serviceFor(e)===newsSource) &&
        matchesLag(e,lag));
  const categories = Array.from(new Set(sourceRows.map((e) => e.category || "未分类")));
  const filtered = sourceRows.filter(
    (e) =>
      (category === "全部" || category === (e.category || "未分类")) &&
      (archive ||
        priority === "全部" ||
        (priority === "高关注" && highAttention(e)) ||
        (priority === "待评级" && e.ai_pending) ||
        (priority === "已评级" && !!e.ai) ||
        (priority === "日程" && agenda(e))) &&
      (!contract ||
        e.symbol === contract ||
        e.x_refs?.[contract] != null || e.ai?.links?.[contract] != null ||
        e.related_instruments?.some((s) => s.replace(/^binance:/, "") === contract)) &&
      (archive ||
        [
          e.title,
          e.author,
          e.ai?.summary,
          e.topic_label,
          e.category,
          ...eventContracts(e),
          ...(e.entities || []),
          ...(e.entity_labels || []),
        ]
          .join(" ")
          .toLowerCase()
          .includes(filter.trim().toLowerCase())),
  );
  const byReceipt = !archive && order==="收录";
  const todayKey=beijingDateTime(clock).slice(0,10);
  const ordered=orderEvents(filtered,clock,order==="关注度",byReceipt);
  const visible=grouped ? groupedEvents(ordered,selection) : ordered;
  const pinnedIndex = pinned ? visible.findIndex(e=>eventKey(e)===pinned) : -1;
  if (pinnedIndex > 0) visible.unshift(...visible.splice(pinnedIndex, 1));
  const selected = visible.find((e) => eventKey(e) === selection) || visible[0];
  const focus = selected && eventKey(selected);
  const choice = selected && preferred?.key === focus ? preferred?.symbol : "";
  const links = selected ? eventContracts(selected) : [];
  const defaultLink =
    (archive && impact && links.find((s) => selected?.ai?.impacts?.[s]?.direction === impact)) || links[0];
  const researchSymbol =
    selected && !["MACRO", "SOCIAL"].includes(selected.symbol)
      ? selected.symbol
      : choice || contract || defaultLink || symbol;
  return (
    <div className="event-grid">
      <aside className="event-filters">
        <h3>{ui("信息来源")}</h3>
        <button
          onClick={() => {
            setSource("全部");
            setSelection("");
            setPaused(null);
            setNewsSource("");
            setLag("all");
            if (stream.current) stream.current.scrollTop = 0;
            setImpact("");
            setReview("total");
            setContract("");
            setCategory("全部");
            setFilter("");
            setPriority("全部");
            setOrder("最新");
            setGrouped(true);
          }}
        >
          {ui("清空筛选")}
        </button>
        {["全部", "Official", "Calendar", "News", "X"].map((s) => (
          <button
            key={s}
            aria-pressed={source === s}
            onClick={() => {
              if (archive) {
                setPriority("全部");
                setFilter("");
                setImpact("");
                setReview("total");
              }
              if(priority==="日程" || s==="Calendar") setPriority("全部");
              if(s==="Calendar")setLag("all");
              setNewsSource("");
              setPinned("");
              setSelection("");
              if(stream.current) stream.current.scrollTop=0;
              setSource(s);
              setCategory("全部");
            }}
          >
            <b>
              {ui({ 全部: "全部", Official: "官方公告", Calendar: "经济日历", News: "新闻", X: "X 动态" }[s] || s)}
            </b>
            <small>
              {s === "全部"
                ? feed.length
                : ui(states[status?.checks.find((c) => c.component === s)?.state || "unknown"])}
            </small>
          </button>
        ))}
        <button
          aria-pressed={archive}
          onClick={() => {
            setSource("Archive");
            setNewsSource("");
            setLag("all");
            setPinned("");
            setCategory("全部");
            setPriority("全部");
            setFilter("");
            setImpact("");
            setReview("total");
            pageTo([]);
          }}
        >
          <b>{ui("新闻档案")}</b>
          <small>{ui("检索 ↗")}</small>
        </button>
        {source==="News" && <label>{ui("新闻来源")}
          <select value={newsSource} onChange={e=>{
            setNewsSource(e.target.value);
            setCategory("全部");setSelection("");
            if(stream.current) stream.current.scrollTop=0;
          }}>
            <option value="">{ui("全部新闻源")}</option>
            {sources.filter(s=>s.channel==="News" || s.key==="other").map(s=>
              <option value={s.key} key={s.key}>{ui(s.name)}</option>)}
          </select>
        </label>}
        {!archive && source!=="Calendar" && priority!=="日程" &&
          <LagFilter value={lag} update={(v)=>{
            setLag(v);setCategory("全部");setSelection("");
            if(stream.current) stream.current.scrollTop=0;
          }}/>}
        <label>
          {ui("关联合约")}
          <select
            aria-label={ui("关联合约")}
            value={contract}
            onChange={(e) => {
              setContract(e.target.value);
              setPreferred(null);
            }}
          >
            <option value="">{ui("全部合约")}</option>
            {symbols.map((s) => (
              <option key={s} value={s}>
                {base(s)}
              </option>
            ))}
          </select>
        </label>
        {archive && (
          <label>
            {ui("合约影响")}
            <select
              aria-label={ui("合约影响")}
              value={impact}
              onChange={(e) => {
                setImpact(e.target.value);
                setPreferred(null);
              }}
            >
              <option value="">{ui("全部方向")}</option>
              {["利好", "利空", "中性", "暂不明确"].map((v) => (
                <option key={v} value={v}>{ui(v)}</option>
              ))}
            </select>
          </label>
        )}
        <label>
          {archive ? ui("本页分类") : ui("事件分类")}
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value={"全部"}>{ui("全部")}</option>
            {categories.map((c) => (
              <option key={c} value={c}>{ui(c)}</option>
            ))}
          </select>
        </label>
        <label>
          {archive ? ui("档案全文") : ui("标题或实体")}
          <input
            type="search"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder={archive ? ui("搜索全部历史新闻") : ui("搜索当前来源")}
            maxLength={100}
          />
        </label>
        <label className="event-group-toggle">
          <input type="checkbox" checked={grouped} onChange={(e) => setGrouped(e.target.checked)} />
          {ui("归并相似报道")}
        </label>
      </aside>
      <section className="event-stream" ref={stream}>
        <div className="event-controls">
          {(archive
            ? ["全部", "高关注", "已评级", "历史补评"]
            : ["全部", "高关注", "待评级", "已评级", "日程"]
          ).map((s) => (
            <button
              key={s}
              title={s === "高关注" ? (ui("AI 重要度或未评级事件的关注分至少 ") + (attentionScore) + ui(" 分")) : ui(s)}
              onClick={() => {
                if(s==="日程"){setSource("全部");setCategory("全部");setLag("all");setNewsSource("");}
                setSelection("");
                if(stream.current) stream.current.scrollTop=0;
                setPriority(s);
                setReview("total");
              }}
              aria-pressed={s === priority}
            >
              {ui(s)}
            </button>
          ))}
          <small>{visible.length} {ui("条")}</small>
          {!archive && <button className="pause-feed" type="button" aria-pressed={!!paused}
            title={paused?ui("回到实时消息"):ui("暂停当前列表，服务器会继续接收新消息")}
            onClick={()=>{
              if(paused){setSelection(""); if(stream.current)stream.current.scrollTop=0;}
              setPaused(paused ? null : events);
            }}>{paused?ui("继续")+(others?" +"+others:""):ui("暂停")}</button>}
          <select aria-label={ui("事件排序")} title={ui("最新按发布时间，收录按到达服务器的时间")} value={archive && order==="收录" ? "最新" : order} onChange={(e) => {setOrder(e.target.value); if(stream.current) stream.current.scrollTop=0;}}>
            <option value={"最新"}>{ui("最新")}</option>
            {!archive && <option value={"收录"}>{ui("收录")}</option>}
            <option value={"关注度"}>{ui("关注度")}</option>
          </select>
        </div>
        {source==="全部" && priority==="全部" && nextEvent && lag==="all" && !filter && !contract && category==="全部" && (
          <button className="next-event" onClick={()=>{setSelection(eventKey(nextEvent));setPriority("日程");if(stream.current)stream.current.scrollTop=0;}}>
            <b>{ui("下个日程")}</b><time>{beijingDateTime(when(nextEvent)).slice(5)}</time>
            <span>{nextEvent.title}</span><small>{ui(relativeTime(when(nextEvent),clock))} ↗</small>
          </button>
        )}
        {inBackfill && (
          <section className="news-audit" aria-label={ui("历史补评汇总")}>
            <small>{ui("全库补评 · 按新闻计数，筛选不改变总数")}</small>
            <div>
              {(Object.keys(reviewOptions) as Review[]).map((k) => (
                <button
                  key={k}
                  aria-pressed={review === k}
                  onClick={() => setReview(k)}
                  title={
                    k === "disputed" ? ui("至少一个合约两次复核方向有分歧，已降为暂不明确") : ui(reviewOptions[k])
                  }
                >
                  <span>{ui(reviewOptions[k])}</span>
                  <b>{summary.value?.[k]?.toLocaleString("zh-CN") ?? "—"}</b>
                </button>
              ))}
            </div>
            {summary.error && <small role="alert">{ui(summary.error)}</small>}
          </section>
        )}
        {archive && (
          <div className="news-pagination">
            <button disabled={!pages.length} onClick={() => pageTo(pages.slice(0, -1))}>
              {ui("‹ 较新")}
            </button>
            <small>{ui("档案第")} {pages.length + 1} {ui("页 · 每页最多 60 条 · 页内排序")}</small>
            <button disabled={!more} onClick={() => more && pageTo([...pages, more])}>
              {ui("较早 ›")}
            </button>
          </div>
        )}
        {archive && archiveFeed.error && <p role="alert">{ui(archiveFeed.error)}</p>}
        {!archive && sectionError && <p role="alert">{ui(sectionError)}</p>}
        {visible.map((e,i) => (
          <WireRow key={eventKey(e)} event={e} selected={selected===e} archive={byReceipt && !agenda(e)}
            pinned={pinned===eventKey(e)} clock={clock} todayKey={todayKey}
            select={()=>{setSelection(eventKey(e));if(preferred?.key!==eventKey(e))setPreferred(null);}}
            step={n=>{
              if(!visible[i+n])return;
              setSelection(eventKey(visible[i+n]));
              const link=stream.current?.querySelectorAll<HTMLButtonElement>("button.event-title")[i+n];
              link?.focus({preventScroll:true});link?.scrollIntoView({block:"nearest"});
            }}/>
        ))}
        {!visible.length && (
          <div className="empty">
            {archive && !archiveFeed.value
              ? ui("正在检索新闻档案")
              : sourceState === "not_configured"
                ? ui("该来源尚未接入")
                : sourceRows.length === 0 && sourceState === "healthy" && source === "News"
                  ? ui("等待新的新闻快讯")
                  : sourceRows.length === 0 && sourceState === "healthy" && source === "X"
                    ? ui("等待符合条件的新帖")
                    : ui("当前筛选没有事件")}
          </div>
        )}
        {source === "X" && (
          <details className="event-sources account-manager">
            <summary>{ui("管理 X 订阅账号")}</summary>
            <Accounts />
          </details>
        )}
      </section>
      {selected ? (
        <Reaction
          key={eventKey(selected)}
          event={selected}
          showReport={showReport}
          showTrader={showTrader}
          symbol={researchSymbol}
          choose={(s) => setPreferred({ key: eventKey(selected), symbol: s })}
          jump={jump}
        />
      ) : (
        <div className="empty event-analysis">{ui("等待可研究事件")}</div>
      )}
    </div>
  );
}
