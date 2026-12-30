"use client";
import { ui } from "./language";
import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, RefreshCw, Settings2, Search } from "lucide-react";
import { Reaction } from "./event-desk";
import { eventKey } from "./event-timeline";
import { read, explain, useReader } from "./reader-tools";
import { symbols } from "./instruments";
import { beijingDateTime, parseBeijingInput } from "./time";
import { base, type EventItem } from "./types";
import { WireRow } from "./wire-row";
import { eventContracts } from "./x-contracts";
import { channelFilter, LagFilter, sources } from "./arrival-filter";

const H = 3600000;
const defaults = {
  q: "",
  source: "",
  feed: "",
  lag: "all",
  author: "",
  symbol: "",
  priority: "all",
  direction: "",
  since: 0,
  asof: 0,
  range: "all",
};
export type LibrarySeed = Partial<typeof defaults> & {
  timing?: {feed: string; label: string; hours: number};
  newsWatch?: {group:string;hours:number};
};
type View = "all" | "following" | "saved";
type Result = { items: EventItem[]; total: number | null; next: string | null; since: number; asof: number };
type Cursor = { keys: string[]; total: number; asof: number; index: number };
type Jump = (s: string, t: number) => void;
const first: Cursor = { keys: [""], total: 0, asof: 0, index: 0 };
const inputTime = (value: number) => (value ? beijingDateTime(value, true).replace(" ", "T") : "");
export function ReadArticle({ event, symbol, jump }: { event: EventItem; symbol: string; jump: Jump }) {
  const [choice, setChoice] = useState("");
  const linked = eventContracts(event);
  const suggestion = linked.includes(symbol) ? symbol : symbols.includes(event.symbol) ? event.symbol : linked[0] || symbol;
  return <Reaction event={event} jump={jump} choose={setChoice} symbol={choice || suggestion} />;
}

export default function NewsLibrary({
  view,
  clock,
  symbol,
  jump,
  seed,
  goBack,
}: {
  view: View;
  clock: number;
  symbol: string;
  jump: Jump;
  seed: LibrarySeed;
  goBack: () => void;
}) {
  const { demo, profile, error: privateError, showEditor, reload, changed } = useReader();
  const baseline = { ...defaults, range: view === "following" ? "24" : "all" };
  const [filter, setFilter] = useState({ ...baseline, ...seed });
  const [query, setQuery] = useState(filter.q);
  const [who, setWho] = useState(filter.author);
  const [draftStart, setDraftStart] = useState(inputTime(filter.since));
  const [draftEnd, setDraftEnd] = useState(inputTime(filter.asof));
  const [validation, setValidation] = useState("");
  const [selection, setSelection] = useState("");
  const [cycle, setCycle] = useState(0);
  const [cursor, setCursor] = useState<Cursor>(first),
    [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const stream = useRef<HTMLElement>(null);
  const follow = view === "following";
  const empty =
    follow && profile && !profile.authors.length && !profile.terms.length && !profile.symbols.length;
  const revision = follow ? profile?.revision : view === "saved" ? changed : 0;
  const [snapshot, setSnapshot] = useState(revision);
  const clockRef = useRef(clock);
  clockRef.current = clock;
  function reset() {
    setResult(null);
    setCursor(first);
    setSelection("");
    setCycle((c) => c + 1);
    setSnapshot(revision);
  }
  function update(patch: LibrarySeed) {
    setValidation("");
    setFilter((f) => {
      const next = { ...f, ...patch };
      if (patch.priority === "direct") {
        next.source = "X";
        next.feed = "";
      }
      else if (next.source !== "X" && next.priority === "direct") next.priority = "all";
      if(patch.priority?.startsWith("news_") && next.source!=="News") {
        next.source="News";
        next.feed="";
      }
      if(next.source!=="News" && next.priority.startsWith("news_"))next.priority="all";
      if(next.source === "Calendar") next.lag="all";
      return next;
    });
    reset();
  }
  function clear() {
    setQuery("");
    setWho("");
    setDraftStart("");
    setDraftEnd("");
    update(baseline);
  }
  function search() {
    if (query.trim().length === 1) {
      setValidation("检索词至少需要 2 个字符。");
      return;
    }
    let since = filter.since,
      asof = filter.asof;
    if (filter.range === "custom") {
      // Preserve the precise report boundary when only the search text changes.
      if(draftStart !== inputTime(since)) since = draftStart ? parseBeijingInput(draftStart) : 0;
      if(draftEnd !== inputTime(asof)) asof = draftEnd ? parseBeijingInput(draftEnd) + 999 : 0;
      if (
        !Number.isFinite(since) ||
        !Number.isFinite(asof) ||
        since < 0 ||
        since > Math.min(asof || Infinity, clockRef.current || Date.now())
      ) {
        setValidation("请检查北京时间范围，起点应早于终点。");
        return;
      }
    }
    update({ q: query.trim(), author: who.trim(), since, asof });
  }
  const invalidated = snapshot !== revision;
  const waitForProfile = follow && !profile;
  useEffect(() => {
    if (invalidated) reset();
  }, [invalidated, revision]);
  const page = cursor.index;
  const boundary = cursor.keys[page] || "";
  const until = cursor.asof;
  useEffect(() => {
    if (invalidated || empty || waitForProfile) return;
    const c = new AbortController();
    setResult(null);
    setError("");
    const params = new URLSearchParams({ view, limit: "40", priority: filter.priority });
    if (filter.lag !== "all") params.set("lag", filter.lag);
    for (const key of ["q", "source", "feed", "author", "symbol", "direction"] as const) {
      if (filter[key]) params.set(key, filter[key]);
    }
    const at = Math.floor(until || filter.asof || clockRef.current || Date.now());
    if (until || filter.asof || Number(filter.range) > 0) params.set("asof", String(at));
    if (filter.since) params.set("since", String(filter.since));
    else if (Number(filter.range) > 0)
      params.set("since", String(Math.max(0, at - Number(filter.range) * H)));
    if (boundary) params.set("cursor", boundary);
    read<Result>("stream?" + params, demo, c.signal)
      .then((data) => {
        if (c.signal.aborted) return;
        setResult(data);
        if (stream.current) stream.current.scrollTop = 0;
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(explain(e));
      });
    return () => c.abort();
  }, [demo, view, filter, boundary, until, cycle, invalidated, empty, waitForProfile]);
  function paginate(delta: number) {
    if (!result) return;
    const index = page + delta;
    if (index < 0 || (delta > 0 && !result.next)) return;
    const keys = cursor.keys.slice(0, page + 1);
    if (result.next) keys.push(result.next);
    setResult(null);
    setSelection("");
    setCursor({ keys, total: result.total ?? cursor.total, asof: result.asof, index });
  }
  const items = empty ? [] : result?.items || [];
  const active = items.find((e) => eventKey(e) === selection) || items[0];
  const total = result?.total ?? cursor.total;
  function focus(index: number) {
    if (!items[index]) return;
    setSelection(eventKey(items[index]));
    const button = stream.current?.querySelectorAll<HTMLButtonElement>(".event-title")[index];
    button?.focus({ preventScroll: true });
    button?.scrollIntoView({ block: "nearest" });
  }
  return (
    <div className="event-grid library-grid">
      <aside className="library-filters">
        <header>
          <h3>{ui("筛选条件")}</h3>
          <button onClick={clear}>{ui("重置")}</button>
        </header>
        {seed.timing && <button type="button" className="wt-return" onClick={goBack}>
            <ChevronLeft size={12}/>{ui("返回")}{ui(seed.timing.label)}{ui("时效")}
        </button>}
        {seed.newsWatch && <button type="button" className="wt-return" onClick={goBack}>
            <ChevronLeft size={12}/>{ui("返回重点新闻")}
        </button>}
        <label>
          {ui("收录时间")}
          <select
            value={filter.range}
            onChange={(e) => {
              const range = e.target.value;
              if (range === "custom") {
                setDraftStart(inputTime(filter.since));
                setDraftEnd(inputTime(filter.asof));
              }
              update({ range, since: 0, asof: 0 });
            }}
          >
            <option value="all">{ui("全部时间")}</option>
            {[2, 8, 24, 72, 168].map((h) => (
              <option key={h} value={h}>
                {ui("近")} {h < 72 ? h + ui(" 小时") : h / 24 + ui(" 天")}
              </option>
            ))}
            <option value="custom">{ui("指定时段")}</option>
          </select>
        </label>
        {filter.range === "custom" && (
          <div className="library-dates">
            <input
              type="datetime-local"
              step="1"
              aria-label={ui("北京时间起点")}
              value={draftStart}
              onChange={(e) => setDraftStart(e.target.value)}
            />
            <input
              type="datetime-local"
              step="1"
              aria-label={ui("北京时间终点")}
              value={draftEnd}
              onChange={(e) => setDraftEnd(e.target.value)}
            />
            <button onClick={search}>{ui("应用时间范围")}</button>
          </div>
        )}
        <label>
          {ui("信息渠道")}
          <select value={filter.feed || filter.source} onChange={(e) => update(channelFilter(e.target.value))}>
            <option value="">{ui("全部渠道")}</option>
            <option value="News">{ui("新闻")}</option>
            <option value="X">{ui("X 订阅")}</option>
            <option value="Official">{ui("官方公告")}</option>
            <option value="Calendar">{ui("经济日历")}</option>
            <optgroup label={ui("具体来源")}>
              {sources.map(s=><option key={s.key} value={s.key}>{ui(s.name)}</option>)}
            </optgroup>
          </select>
        </label>
        {filter.source!=="Calendar" && <LagFilter value={filter.lag} update={(lag)=>update({lag})}/>}
        <label>
          {ui("重点筛选")}
          <select value={filter.priority} onChange={(e) => update({ priority: e.target.value })}>
            <option value="all">{ui("不限")}</option>
            <option value="major">{ui("AI 4–5 分")}</option>
            <option value="linked">{ui("有关联合约")}</option>
            <option value="direct">{ui("X 原帖关联合约")}</option>
            <option value="image">{ui("含图片转录")}</option>
            <option value="uncertain">{ui("方向有分歧")}</option>
            <option value="pending">{ui("等待评级")}</option>
            <optgroup label={ui("新闻追踪")}>
              <option value="news_focus">{ui("重点新闻")}</option>
              <option value="news_lowered">{ui("复核后降级")}</option>
              <option value="news_unclear">{ui("合约方向待定")}</option>
              <option value="news_unverified">{ui("新闻待核实")}</option>
            </optgroup>
          </select>
        </label>
        <label>
          {ui("关联标的")}
          <select value={filter.symbol} onChange={(e) => update({ symbol: e.target.value })}>
            <option value="">{ui("全部合约")}</option>
            {symbols.map((s) => (
              <option key={s} value={s}>
                {base(s)}
              </option>
            ))}
          </select>
        </label>
        <label>
          {ui("AI 影响判断")}
          <select value={filter.direction} onChange={(e) => update({ direction: e.target.value })}>
            <option value="">{ui("全部方向")}</option>
            {["利好", "利空", "中性", "暂不明确"].map((v) => (
              <option key={v} value={v}>{ui(v)}</option>
            ))}
          </select>
        </label>
        <label>
          {ui("发布者")}
          <input
            type="search"
            maxLength={80}
            placeholder={ui("完整名称或 @账号")}
            value={who}
            onChange={(e) => setWho(e.target.value)}
            onBlur={() => {
              if (filter.author !== who.trim()) update({ author: who.trim() });
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.nativeEvent.isComposing) search();
            }}
          />
        </label>
        {filter.author && (
          <button
            className="clear-author"
            onClick={() => {
              setWho("");
              update({ author: "" });
            }}
          >
            {ui("移除发布者条件")}
          </button>
        )}
        <p>{ui("北京时间，按收录时间倒序。评级可能随复核更新。")}</p>
      </aside>
      <section className="event-stream" ref={stream}>
        <div className="library-search">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              search();
            }}
          >
            <label>
              <Search size={15} />
              <input
                aria-label={ui("全库关键词")}
                type="search"
                placeholder={ui("搜索全文、作者、图片文字与引用…")}
                maxLength={80}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <button type="submit" className="reader-primary">
              {ui("检索")}
            </button>
            <button type="button" onClick={reset} aria-label={ui("刷新当前检索")}>
              <RefreshCw size={15} />
            </button>
          </form>
          {validation && <p role="alert">{ui(validation)}</p>}
          {follow && (
            <div className="library-follow">
              {profile ? (
                <>
                  <button onClick={showEditor}>
                    <Settings2 size={14} />
                    {ui("编辑关注")}
                  </button>
                  <span>
                    {[...profile.symbols.map(base), ...profile.terms, ...profile.authors].join(" · ") || ui("未设置条件")}
                  </span>
                </>
              ) : (
                <button onClick={reload}>{privateError ? ui("读取失败 · 重试") : ui("读取关注中…")}</button>
              )}
            </div>
          )}
          {result && !empty && (
            <div className="library-total">
              <small>
                {ui("共")} <b>{total.toLocaleString("zh-CN")}</b> {ui("条")}{" "}
                {result.since ? beijingDateTime(result.since).slice(5) + ui(" 至 ") : ui("· 截至 ")}
                {beijingDateTime(result.asof).slice(5)}
              </small>
              <button disabled={page <= 0} aria-label={ui("上一页")} onClick={() => paginate(-1)}>
                <ChevronLeft size={15} />
              </button>
              <span>
                {page + 1} / {Math.max(page + 1, Math.ceil(total / 40))}
              </span>
              <button disabled={!result.next} aria-label={ui("下一页")} onClick={() => paginate(1)}>
                <ChevronRight size={15} />
              </button>
            </div>
          )}
        </div>
        {empty ? (
          <div className="reader-empty">
            <strong>{ui("关注你在意的线索")}</strong>
            <p>{ui("选择合约、作者或关键词，系统会在新闻、X 与图片文字中一起查找。")}</p>
            <button className="reader-primary" onClick={showEditor}>
              {ui("设置关注")}
            </button>
          </div>
        ) : error ? (
          <div className="reader-empty" role="alert">
            {ui(error)}
            <button onClick={reset}>{ui("重新读取")}</button>
          </div>
        ) : !result ? (
          <div className="empty">{follow && privateError ? ui("无法读取个人关注") : ui("正在检索…")}</div>
        ) : !items.length ? (
          <div className="reader-empty">
            <strong>{view === "saved" ? ui("没有匹配的收藏") : ui("这组条件下没有记录")}</strong>
            <p>
              {view === "saved" ? ui("在消息右侧点击收藏，随时回来查看。") : ui("可以放宽时段，或选择其他来源。")}
            </p>
            <button onClick={clear}>{ui("清空筛选")}</button>
          </div>
        ) : (
          items.map((e, i) => (
            <WireRow
              key={eventKey(e)}
              event={e}
              selected={e === active}
              select={() => setSelection(eventKey(e))}
              step={(delta) => focus(i + delta)}
              clock={clock}
              archive
            />
          ))
        )}
        {!!items.length && result?.next && (
          <button className="more-wire" onClick={() => paginate(1)}>
            {ui("继续阅读较早消息")} <ChevronRight size={15} />
          </button>
        )}
      </section>
      {active ? (
        <ReadArticle key={eventKey(active)} event={active} symbol={filter.symbol || symbol} jump={jump} />
      ) : (
        <div className="reader-empty">{ui("选中消息查看原文、判断依据和市场反应")}</div>
      )}
    </div>
  );
}
