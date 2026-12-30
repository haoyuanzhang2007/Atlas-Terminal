"use client";
import { ui } from "./language";
import { useState, useEffect } from "react";
import {
  ArrowLeft,
  ArrowUpRight,
  BookmarkCheck,
  CalendarDays,
  Check,
  ChevronRight,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { base, fmt, type EventItem } from "./types";
import { beijingDateTime } from "./time";
import { read, explain, useReader } from "./reader-tools";
import { eventKey, when, groupedEvents, eventMove } from "./event-timeline";
import { WireRow, sourceName } from "./wire-row";
import { type LibrarySeed, ReadArticle } from "./news-library";

type Counts = { total: number; major: number; linked: number; pending: number; images: number };
type Move = {
  symbol: string;
  state: "complete" | "missing" | "pending";
  change: number | null;
  first: number | null;
  last: number | null;
  high: number | null;
  low: number | null;
  bars: number;
};
type Brief = {
  since: number;
  asof: number;
  totals: Counts;
  sources: (Counts & { source: string; author: string | null; latest: number })[];
  links: { symbol: string; positive: number; negative: number; total: number }[];
  items: EventItem[];
  upcoming: EventItem[];
  moves: { start: number; end: number; expected: number; items: Move[] };
};
type Props = {
  clock: number;
  symbol: string;
  jump: (s: string, t: number) => void;
  explore: (q: LibrarySeed) => void;
};
const hour = 3600000;
const short = (t: number) => beijingDateTime(t).slice(5);
const at = (t: number) => beijingDateTime(t).slice(11);
function Moves({ data, explore, jump }: { data: Brief; explore: Props["explore"]; jump: Props["jump"] }) {
  const [sort, setSort] = useState("幅度");
  const moves = data.moves.items
    .slice()
    .sort((a, b) =>
      a.change == null || b.change == null
        ? Number(a.change == null) - Number(b.change == null)
        : sort === "幅度"
          ? Math.abs(b.change) - Math.abs(a.change)
          : b.change - a.change,
    );
  const bound = Math.max(0.01, ...moves.map((v) => Math.abs(v.change || 0)));
  const n = moves.filter((v) => v.change != null && v.change > 0).length;
  const m = moves.filter((v) => v.change != null && v.change < 0).length;
  const missing = moves.filter((v) => v.change == null).length;
  return (
    <aside className="brief-moves">
      <header>
        <h3>{ui("区间行情")}</h3>
        <button aria-pressed={sort === "幅度"} onClick={() => setSort("幅度")}>
          {ui("波动最大")}
        </button>
        <button aria-pressed={sort === "涨跌"} onClick={() => setSort("涨跌")}>
          {ui("涨跌排序")}
        </button>
      </header>
      <div className="brief-breadth">
        <span className="pos">{n} {ui("涨")}</span>
        <i>
          <b style={{ width: (n / moves.length) * 100 + "%" }} />
          <b style={{ width: (m / moves.length) * 100 + "%" }} />
        </i>
        <span className="neg">{m} {ui("跌")}</span>
      </div>
      <p>
        {ui(short(data.moves.start))} — {ui(short(data.moves.end))}
        {missing > 0 && ui(" · " + missing) + ui(" 份不完整")}
      </p>
      <table aria-label={ui("回顾区间合约表现")}>
        <thead>
          <tr>
            <th>{ui("永续合约")}</th>
            <th>{ui("相对幅度")}</th>
            <th>{ui("区间涨跌")}</th>
            <th>{ui("消息")}</th>
          </tr>
        </thead>
        <tbody>
          {moves.map((r) => {
            const signal = data.links.find((l) => l.symbol === r.symbol);
            const info =
              r.state === "complete"
                ? "开 " +
                  fmt(r.first, 6) +
                  " · 高 " +
                  fmt(r.high, 6) +
                  " · 低 " +
                  fmt(r.low, 6) +
                  " · 收 " +
                  fmt(r.last, 6)
                : "可用 " + r.bars + " / " + data.moves.expected + " 根";
            return (
              <tr key={r.symbol} title={ui(info)}>
                <td>
                  <button
                    disabled={!data.moves.expected}
                    title={ui(info) + ui(" · 定位区间起点")}
                    onClick={() => jump(r.symbol, data.moves.start)}
                  >
                    {base(r.symbol)} <ArrowUpRight size={12} />
                  </button>
                </td>
                <td>
                  {r.change != null ? (
                    <span className="reaction-bar">
                      <i
                        data-rise={r.change >= 0}
                        style={{ width: (Math.abs(r.change) * 50) / bound + "%" }}
                      />
                    </span>
                  ) : null}
                </td>
                <td className={r.change == null ? "muted" : r.change > 0 ? "pos" : r.change < 0 ? "neg" : ""}>
                  {r.change === null ? (r.state === "pending" ? "未到期" : "缺行情") : eventMove(r.change)}
                </td>
                <td>
                  {signal ? (
                    <button
                      title={
                        ui("查看 ") +
                        base(r.symbol) +
                        ui(" 的关联消息，AI 判断利好 ") +
                        signal.positive +
                        ui(" 条，利空 ") +
                        signal.negative +
                        ui(" 条")
                      }
                      onClick={() => explore({ symbol: r.symbol, priority: "linked" })}
                    >
                      {signal.total} <ChevronRight size={13} />
                    </button>
                  ) : (
                    <small>—</small>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p>
        {ui("只统计区间内已收盘且连续的分钟线。合约名定位 K 线，消息数查看 AI 关联依据。同期涨跌不代表由消息引起。")}
      </p>
    </aside>
  );
}
export default function SessionBrief({ clock, symbol, jump, explore }: Props) {
  const { profile, save, busy, demo, error: privateError, reload } = useReader();
  const [range, setRange] = useState({ hours: 8, since: 0 });
  const [cycle, setCycle] = useState(0),
    [feedback, setFeedback] = useState("");
  const [result, setResult] = useState<Brief | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<EventItem | null>(null);
  const [filter, setFilter] = useState("精选");
  function change(hours: number, since = 0) {
    setRange({ hours, since });
    setFeedback("");
    setSelected(null);
    setFilter("精选");
  }
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setResult(null);
    const params = range.since ? "since=" + range.since : "hours=" + range.hours;
    read<Brief>("brief?" + params, demo, controller.signal)
      .then((r) => {
        if (!controller.signal.aborted) setResult(r);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(explain(e));
      });
    return () => controller.abort();
  }, [range, demo, cycle]);
  const checkpoint = profile?.checkpoint || 0;
  const outdated = !!checkpoint && clock - checkpoint > 168 * hour;
  const list = groupedEvents((result?.items || []).filter((e) => filter === "精选" || filter === e.source));
  function lookup(patch: LibrarySeed) {
    if (result) explore({ range: "custom", since: result.since, asof: result.asof, ...patch });
  }
  async function mark() {
    if (!profile || !result) return;
    try {
      await save({ ...profile, checkpoint: result.asof });
      setFeedback("已记住阅读进度");
    } catch (e) {
      setFeedback(explain(e));
    }
  }
  const sources = result?.sources || [];
  const tweets = sources.filter((s) => s.source === "X").reduce((n, s) => n + s.total, 0);
  return (
    <section className="brief-work">
      <div className="brief-toolbar">
        <div>
          {[2, 8, 12, 24, 72].map((h) => (
            <button key={h} aria-pressed={!range.since && range.hours === h} onClick={() => change(h)}>
              {h === 72 ? ui("3 天") : h + ui(" 小时")}
            </button>
          ))}
          {checkpoint > 0 && (
            <button
              aria-pressed={!!range.since}
              onClick={() =>
                outdated
                  ? explore({ since: checkpoint, asof: clock, range: "custom" })
                  : change(0, checkpoint)
              }
            >
              {ui("从上次读到")}
            </button>
          )}
        </div>
        <span>
          {result ? ui(short(result.since) + " — " + short(result.asof)) + ui(" 北京时间") : ui("读取收录时间…")}
        </span>
        <button
          title={ui("重新获取最新收录的消息")}
          aria-label={ui("刷新回顾")}
          onClick={() => {
            setSelected(null);
            setFeedback("");
            setCycle((n) => n + 1);
          }}
        >
          <RefreshCw size={14} />
        </button>
        <button
          className="reader-primary"
          disabled={!result || !profile || busy || checkpoint >= (result?.asof || 0)}
          title={ui("下次打开回顾时，可以从本次截止时间继续")}
          onClick={mark}
        >
          {result && checkpoint >= result.asof ? <Check size={15} /> : <BookmarkCheck size={15} />}
          {result && checkpoint >= result.asof ? ui("已记住进度") : ui("读到这里")}
        </button>
      </div>
      {error ? (
        <div className="reader-empty" role="alert">
          {ui(error)}
          <button onClick={() => change(8)}>{ui("返回八小时回顾")}</button>
        </div>
      ) : !result ? (
        <div className="empty">{ui("正在汇总消息与收盘行情…")}</div>
      ) : (
        <div className="brief-body">
          <aside className="brief-index">
            <p className="brief-label">{ui("本段新收录")}</p>
            <button className="brief-count" onClick={() => lookup({})} title={ui("查看本时段全部收录")}>
              <b>{result.totals.total.toLocaleString("zh-CN")}</b> {ui("条")} <ArrowUpRight size={16} />
            </button>
            <button onClick={() => lookup({ priority: "major" })}>
              {ui("AI 4–5 分")} <strong>{result.totals.major}</strong>
            </button>
            <button onClick={() => lookup({ priority: "linked" })}>
              {ui("关联合约")} <strong>{result.totals.linked}</strong>
            </button>
            <button onClick={() => lookup({ source: "X" })}>
              {ui("X 订阅")} <strong>{tweets}</strong>
            </button>
            <button onClick={() => lookup({ priority: "image" })}>
              {ui("图片转录")} <strong>{result.totals.images}</strong>
            </button>
            {!!result.totals.pending && (
              <button onClick={() => lookup({ priority: "pending" })}>
                {ui("评级中")} <strong>{result.totals.pending}</strong>
              </button>
            )}
            <h3>{ui("来源分布")}</h3>
            {sources.map((r) => (
              <button
                key={r.source + "/" + r.author}
                onClick={() => lookup({ source: r.source, author: r.author || "" })}
                title={ui("最近收录 ") + beijingDateTime(r.latest, true)}
              >
                <span>
                  {r.source === "X" ? "@" : ""}
                  {r.author || ui(sourceName[r.source])}
                </span>
                <strong>{r.total}</strong>
              </button>
            ))}
            <p>{ui("按收录条数统计，分类可重叠。由发布时间判断消息新旧。")}</p>
            <hr />
            {privateError ? (
              <button onClick={reload}>{ui("重新读取进度")}</button>
            ) : (
              <p>
                {checkpoint ? ui("上次读到 ") + ui(short(checkpoint)) : ui("点击「读到这里」记住本次进度。")}
                {outdated && ui(" · 超过七天，点击后进入全库检索。")}
              </p>
            )}
            {feedback && <p role="status">{ui(feedback)}</p>}
          </aside>
          <div className="brief-stories">
            <div className="brief-title">
              <h2>{ui("这段时间发生了什么")}</h2>
              <button
                title={ui("仅填入时间范围，由你确认发送")}
                onClick={() =>
                  window.dispatchEvent(
                    new CustomEvent("atlas-brief", { detail: { since: result.since, asof: result.asof } }),
                  )
                }
              >
                <Sparkles size={14} />
                {ui("问行情 AI")}
              </button>
            </div>
            <div className="brief-facets">
              {["精选", "News", "X", "Official"]
                .filter((k) => k === "精选" || result.items.some((e) => e.source === k))
                .map((k) => (
                  <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>
                    {k === "X" ? ui("X 订阅") : ui(sourceName[k] || k)}
                  </button>
                ))}
              <button onClick={() => lookup(filter === "精选" ? {} : { source: filter })}>
                {ui("查看全部记录")} <ChevronRight size={14} />
              </button>
            </div>
            <div className="brief-agenda">
              <b>
                <CalendarDays size={14} />
                {ui("未来七天")}
              </b>
              {result.upcoming.length ? (
                result.upcoming.slice(0, 2).map((e) => (
                  <button key={eventKey(e)} onClick={() => setSelected(e)}>
                    <time>
                      {beijingDateTime(when(e)).slice(0, 10) === beijingDateTime(clock).slice(0, 10)
                        ? ui(at(when(e)))
                        : ui(short(when(e)))}
                    </time>
                    <span>{e.title}</span>
                    <ChevronRight size={13} />
                  </button>
                ))
              ) : (
                <span>{ui("暂无已收录的日程")}</span>
              )}
            </div>
            <section className="event-stream">
              {list.map((e, i) => (
                <WireRow
                  key={eventKey(e)}
                  event={e}
                  selected={selected === e}
                  clock={clock}
                  select={() => setSelected(e)}
                  step={(n) => {
                    const target = list[i + n];
                    if (!target) return;
                    setSelected(target);
                    document
                      .querySelectorAll<HTMLButtonElement>(".brief-stories .event-title")
                      [i + n]?.focus();
                  }}
                />
              ))}
              {!list.length && <div className="reader-empty">{ui("这段时间尚无新收录。")}</div>}
              <p className="brief-rule">
                {ui("按重要度、主管机构、合约关联与收录时间选取至多 18 条。为订阅和公告保留位置，相似标题合并。使用当前评级。")}
              </p>
            </section>
          </div>
          {selected ? (
            <div className="brief-read">
              <button onClick={() => setSelected(null)}>
                <ArrowLeft size={14} />
                {ui("返回区间行情")}
              </button>
              <ReadArticle key={eventKey(selected)} event={selected} symbol={symbol} jump={jump} />
            </div>
          ) : (
            <Moves data={result} jump={jump} explore={lookup} />
          )}
        </div>
      )}
    </section>
  );
}
