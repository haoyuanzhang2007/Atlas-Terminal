"use client";

import { ui } from "./language";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  ArrowUpRight,
  ChevronDown,
  CandlestickChart,
  FileText,
  Image as Photo,
  Info,
  ListFilter,
  RefreshCw,
  Search,
  UsersRound,
  Waypoints,
  X,
} from "lucide-react";
import { base } from "./types";
import { BookmarkTools } from "./reader-tools";
import { beijingDateTime, labelTime, wireDuration } from "./time";
import {
  blank,
  fits,
  matches,
  menu,
  postLabel,
  sections,
  side,
  usePostBody,
  useTraderFeed,
  type Kind,
  type Note,
  type Post,
  type Selection,
} from "./trader-feed";

type Jump = (symbol: string, time: number) => void;
type Focus = { id: string; person: string; asset: string; record?: string };
type Props = { demo: boolean; open: (key: string) => void; jump: Jump };
type FilterKey = "author" | "symbol" | "person";
const EMPTY: Post[] = [];
const PER_PAGE = 45;

function initial() {
  const params = new URLSearchParams(
    typeof location === "undefined" ? "" : location.search,
  );
  const hours = Number(params.get("hours") || "168");
  return {
    post: (params.get("post") || "").slice(0, 2048),
    hours: [24, 72, 168, 720].includes(hours) ? hours : 168,
  };
}
function clean(text: string) {
  return text
    .replace(/https?:\/\/t\.co\/[A-Za-z0-9]+/g, "")
    .replace(/\s+/g, " ")
    .trim();
}
function subject(n: Note) {
  return n.symbol ? base(n.symbol) : n.instrument;
}
function key(n: Note) {
  return JSON.stringify([
    n.actor,
    n.source,
    n.instrument,
    n.action,
    n.side,
    n.evidence,
  ]);
}
function focus(p: Post, n?: Note, symbol?: string): Focus {
  return {
    id: p.id,
    person: n?.person || "",
    asset: symbol || n?.symbol || "",
    record: n ? key(n) : undefined,
  };
}
function showName(k: FilterKey, name: string) {
  return k === "symbol" ? base(name) : k === "author" ? "@" + name : name;
}

function Picker({
  label,
  choice,
  list,
  field,
  select,
}: {
  label: string;
  choice: string;
  list: [string, number][];
  field: FilterKey;
  select: (v: string) => void;
}) {
  return (
    <label className="xt-picker">
      <select
        aria-label={ui(label)}
        value={choice}
        onChange={(e) => select(e.target.value)}
      >
        <option value="">{ui(label)}</option>
        {choice && !list.some(([k]) => k === choice) && (
          <option value={choice}>{ui(showName(field, choice))} · 0</option>
        )}
        {list.map(([k, count]) => (
          <option key={k} value={k}>
            {ui(showName(field, k))} · {count}
          </option>
        ))}
      </select>
      <ChevronDown size={13} />
    </label>
  );
}

function QuoteSide({ note: n }: { note: Note }) {
  const signed = side(n);
  return (
    <span className="xt-action">
      {ui(n.action)}
      {signed && (
        <em
          data-side={
            signed.includes("多")
              ? "long"
              : signed.includes("空")
                ? "short"
                : ""
          }
        >
          {ui(signed)}
        </em>
      )}
    </span>
  );
}

function fieldSummary(n: Note) {
  const primary = n.facts.filter(
    (f) => !f.label.includes("收益率") && f.label !== "监控时间",
  );
  const wanted =
    n.action === "已平仓"
      ? ["平仓数量", "已实现盈亏", "平仓均价"]
      : n.action === "已加仓"
        ? ["本次加仓", "加仓价格", "总持仓量"]
        : n.action === "已减仓"
          ? ["减仓数量", "剩余持仓量", "成交价格"]
          : ["持仓数量", "开仓均价", "未实现盈亏", "入场均价"];
  const chosen = wanted
    .flatMap((label) => primary.filter((f) => f.label === label))
    .slice(0, 2);
  return chosen.length ? chosen : primary.slice(0, 2);
}

function RowList({
  rows,
  selected,
  pick,
  notice,
}: {
  rows: Post[];
  selected?: string;
  pick: (p: Post) => void;
  notice: ReactNode;
}) {
  const [shown, setShown] = useState(PER_PAGE);
  const list = useRef<HTMLDivElement>(null);
  const prev = useRef("");
  const index = rows.findIndex((p) => p.id === selected);
  const visible = Math.max(shown, index + 1);
  useEffect(() => {
    if (!selected || selected === prev.current) return;
    prev.current = selected;
    list.current
      ?.querySelector<HTMLElement>('[aria-current="true"]')
      ?.scrollIntoView({ block: "nearest" });
  }, [selected]);
  return (
    <aside className="xt-queue" aria-label={ui("订阅动态")}>
      <div className="xt-slim">
        <strong>{ui("订阅动态")}</strong>
        <span>{rows.length} {ui("帖 · 按收录时间")}</span>
      </div>
      {notice}
      <div
        ref={list}
        className="xt-scroll xt-list"
        onScroll={(e) => {
          const el = e.currentTarget;
          if (
            el.scrollTop + el.clientHeight > el.scrollHeight - 220 &&
            visible < rows.length
          )
            setShown(visible + PER_PAGE);
        }}
        onKeyDown={(e) => {
          if (
            !["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key) ||
            !rows.length
          )
            return;
          e.preventDefault();
          const next =
            e.key === "Home"
              ? 0
              : e.key === "End"
                ? rows.length - 1
                : Math.min(
                    rows.length - 1,
                    Math.max(0, index + (e.key === "ArrowDown" ? 1 : -1)),
                  );
          pick(rows[next]);
          requestAnimationFrame(() =>
            list.current
              ?.querySelector<HTMLButtonElement>('[aria-current="true"]')
              ?.focus({ preventScroll: true }),
          );
        }}
      >
        {rows.slice(0, visible).map((p) => {
          const linked = Object.keys(p.links);
          return (
            <button
              key={p.id}
              type="button"
              tabIndex={selected === p.id ? 0 : -1}
              aria-current={selected === p.id}
              className="xt-row"
              onClick={() => pick(p)}
            >
              <span className="xt-row-meta">
                <b
                  data-kind={
                    p.groups.includes("change")
                      ? "change"
                      : p.pending
                        ? "wait"
                        : ""
                  }
                >
                  {ui(postLabel(p))}
                </b>
                <span>@{p.author || ui("未标注")}</span>
                <time title={ui("北京时间")}>
                  {beijingDateTime(p.received || p.published).slice(5)}
                </time>
              </span>
              <strong>{clean(p.summary || p.title) || ui("查看图片与引用")}</strong>
              {p.match && (
                <span className="xt-fragment">
                  {ui(p.match.field)} · {p.match.text}
                </span>
              )}
              <span className="xt-row-links">
                {linked.length ? (
                  linked.slice(0, 4).map((s) => (
                    <b key={s} data-direct={p.links[s].basis === "record"}>
                      {base(s)}
                    </b>
                  ))
                ) : (
                  <span>{p.pending ? ui("正在核对") : ui("未对应合约")}</span>
                )}
                {linked.length > 4 && <span>+{linked.length - 4}</span>}
                {p.photo_count > 0 && (
                  <span className="xt-picture">
                    <Photo size={12} />
                    {p.photo_count}
                  </span>
                )}
              </span>
            </button>
          );
        })}
        {rows.length > visible && (
          <button
            className="xt-more"
            onClick={() => setShown(visible + PER_PAGE)}
          >
            {ui("再看")} {Math.min(PER_PAGE, rows.length - visible)} {ui("帖")}
          </button>
        )}
      </div>
    </aside>
  );
}

function RecordTable({
  post,
  current,
  select,
  filter,
  readSource,
}: {
  post: Post;
  current?: Note;
  select: (n: Note) => void;
  filter: Selection;
  readSource: (s: string) => void;
}) {
  const [showAll, setShowAll] = useState(false);
  const visible = showAll
    ? post.notes
    : post.notes.filter((n, i) => i < 6 || n === current);
  const count = post.notes.filter((n) => fits(n, filter)).length;
  const partial = filter.person || filter.symbol || filter.kind !== "all";
  return (
    <section className="xt-records" aria-label={ui("本帖交易记录")}>
      <div className="xt-band">
        <h3>
          {ui("交易员记录")} <i>{post.notes.length}</i>
        </h3>
        <span>
          {partial && count < post.notes.length
            ? count
              ? count + ui(" 条符合筛选 · 其余为同帖记录")
              : ui("筛选仅命中帖子提及")
            : ui("点选记录查看时间线")}
        </span>
      </div>
      <div className="xt-columns">
        <span>{ui("标的与主体")}</span>
        <span>{ui("帖内动作")}</span>
        <span>{ui("依据与原始数值")}</span>
      </div>
      {visible.map((n, i) => {
        const facts = fieldSummary(n);
        const selected = current === n;
        return (
          <div
            key={key(n) + i}
            data-selected={selected}
            data-other={!fits(n, filter)}
            className="xt-proof"
          >
            <button
              className="xt-pick"
              type="button"
              aria-pressed={selected}
              onClick={() => select(n)}
            >
              <span>
                <strong>{ui(subject(n))}</strong>
                <span title={ui(n.actor)}>{ui(n.actor)}</span>
              </span>
              <QuoteSide note={n} />
              {facts.length ? (
                <span className="xt-key-facts">
                  {facts.map((f) => (
                    <span key={f.label}>
                      {ui(f.label)} <strong>{f.value}</strong>
                    </span>
                  ))}
                </span>
              ) : (
                <span className="xt-brief-evidence">{n.evidence}</span>
              )}
            </button>
            {selected && (
              <div className="xt-expanded">
                {n.opposed && (
                  <p className="xt-hint">
                    {ui("同一名称在本帖出现相反方向，请对照原文和图中时点。")}
                  </p>
                )}
                <span>
                  {n.origin === "block" ? ui("图中文字") : ui("AI 摘录")} · {ui(n.source)}
                </span>
                <button type="button" onClick={() => readSource(n.source)}>
                  {ui("核对")}{ui(n.source)} ↓
                </button>
                {!n.symbol && <span>{ui("未匹配终端合约")}</span>}
                {n.facts.length ? (
                  <dl>
                    {n.facts.map((f) => (
                      <div key={f.label}>
                        <dt>{ui(f.label)}</dt>
                        <dd>{f.value}</dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <p>{n.evidence}</p>
                )}
              </div>
            )}
          </div>
        );
      })}
      {post.notes.length > 6 && (
        <button
          type="button"
          className="xt-more"
          onClick={() => setShowAll(!showAll)}
        >
          {showAll
            ? ui("收起其他记录")
            : ui("查看全部 ") + post.notes.length + ui(" 条记录")}
        </button>
      )}
      <p className="xt-warning">
        <Info size={13} />{" "}
        {ui("按原帖整理，截图只代表图示时点。图中文字和数值可能有识别误差。")}
      </p>
    </section>
  );
}

function Detail({
  p,
  current,
  symbol,
  select,
  open,
  filter,
  demo,
}: {
  p: Post;
  current?: Note;
  symbol: string;
  select: (n?: Note, s?: string) => void;
  open: Props["open"];
  filter: Selection;
  demo: boolean;
}) {
  const full = usePostBody(p, demo);
  const [unfold, setUnfold] = useState(false);
  const [source, setSource] = useState("");
  const inner = useRef<HTMLElement>(null);
  const title = full.body?.title || p.title;
  const long = title.length > 420 || title.split("\n").length > 9;
  const age = p.received ? p.received - p.published : null;
  const transcript = full.body?.transcripts || [];
  const quote = full.body?.quote;
  function readSource(s: string) {
    setSource(s);
    if (s === "正文") setUnfold(true);
  }
  useEffect(() => {
    if (!source) return;
    const target = [
      ...(inner.current?.querySelectorAll<HTMLElement>("[data-proof-source]") ||
        []),
    ].find((n) => n.dataset.proofSource === source);
    if (!target) return;
    if (target instanceof HTMLDetailsElement) target.open = true;
    target.scrollIntoView({ block: "nearest" });
    target.focus({ preventScroll: true });
    setSource("");
  }, [source, full.body, unfold]);
  function inspect() {
    window.dispatchEvent(
      new CustomEvent("atlas-event", {
        detail: { source: "X", id: p.id, symbol },
      }),
    );
  }
  return (
    <article
      ref={inner}
      className="xt-scroll xt-article"
      aria-label={ui("交易员动态原帖")}
    >
      <header>
        <div>
          <b>@{p.author || ui("未标注")}</b>
          {p.score && (
            <span title={ui("跟踪价值不代表交易胜率")}>{ui("跟踪")} {p.score}/5</span>
          )}
        </div>
        <div>
          <button type="button" onClick={inspect}>
            {ui("问行情 AI")} <ArrowUpRight size={13} />
          </button>
          <button type="button" onClick={() => open("X/" + p.id)}>
            {ui("市场反应")} <ArrowUpRight size={13} />
          </button>
        </div>
      </header>
      <div className="xt-clock">
        <span>{beijingDateTime(p.published, true)} {ui("发布")}</span>
        <span
          title={p.received ? beijingDateTime(p.received, true) + ui(" 收录") : ""}
        >
          {age == null || age < 0
            ? ui("收录用时未知")
            : ui(wireDuration(age)) + ui(" 后收录")}
        </span>
        <span>{ui("北京时间")}</span>
      </div>
      {p.summary && (
        <section className="xt-summary">
          <span>{ui("AI 摘要")}</span>
          <h2>{p.summary}</h2>
        </section>
      )}
      {p.pending && (
        <p className="xt-pending">
          {ui("原帖已到达，正在核对")}{p.photo_count ? p.photo_count + ui(" 张图片和") : ""}
          {ui("标的。")}
        </p>
      )}
      <section className="xt-text" tabIndex={-1} data-proof-source="正文">
        {p.summary && <b>{ui("原帖")}</b>}
        <p className={!unfold && long ? "xt-clamp" : ""}>
          {ui(title || "作者没有附加文字")}
        </p>
        {(long || p.long) && (
          <button
            aria-expanded={unfold}
            onClick={() => setUnfold(!unfold)}
            type="button"
          >
            {unfold ? ui("收起正文") : ui("展开完整正文")}
          </button>
        )}
        {full.loading && <small>{ui("正在读取图文…")}</small>}
        {full.error && (
          <button type="button" onClick={full.retry}>
            {ui(full.error)} {ui("· 重试")}
          </button>
        )}
      </section>
      {quote?.text && (
        <blockquote data-proof-source="引用" tabIndex={-1}>
          <span>{ui("引用")} {quote.author ? "@" + quote.author : ""}</span>
          <p>{quote.text}</p>
        </blockquote>
      )}
      <BookmarkTools
        key={p.id}
        event={{
          source: "X",
          id: p.id,
          symbol: "SOCIAL",
          author: p.author,
          published: p.published,
          title: p.title,
          url: p.url || undefined,
        }}
      />
      {!!p.notes.length && (
        <RecordTable
          post={p}
          filter={filter}
          current={current}
          select={select}
          readSource={readSource}
        />
      )}
      {!p.notes.length && p.category === "position" && (
        <p className="xt-hint">
          {ui("此帖被归入仓位相关内容。原文中的持仓、计划和成交尚未逐项核实。")}
        </p>
      )}
      {Object.keys(p.links).length > 0 && (
        <section className="xt-mentions">
          <div className="xt-band">
            <h3>{ui("合约依据")}</h3>
            <span>{ui("提及不代表持仓")}</span>
          </div>
          {Object.entries(p.links).map(([s, l]) => (
            <div key={s} data-current={s === symbol}>
              <button
                type="button"
                onClick={() =>
                  select(
                    p.notes.find((n) => n.symbol === s),
                    s,
                  )
                }
              >
                {base(s)}
              </button>
              <span>
                {l.basis === "record"
                  ? ui("帖内记录")
                  : l.basis === "mention"
                    ? ui("文字提及")
                    : ui("旧关联有图文")}
                {l.excerpt && <small>{l.excerpt}</small>}
              </span>
              <button type="button" onClick={() => readSource(l.source)}>
                {ui("核对")}{ui(l.source)} ↓
              </button>
            </div>
          ))}
        </section>
      )}
      {transcript.length > 0 && (
        <section className="xt-images">
          <div className="xt-band">
            <h3>{ui("图片文字")}</h3>
            <span>{ui("按原帖顺序")}</span>
          </div>
          {transcript.map((t, i) => (
            <details key={i} tabIndex={-1} data-proof-source={"图" + (i + 1)}>
              <summary>
                <Photo size={14} />
                <b>{ui("图")}{i + 1}</b>
                <span>{clean(t).slice(0, 65) || ui("无可辨文字")}</span>
                <ChevronDown size={14} />
              </summary>
              <p>{ui(t)}</p>
            </details>
          ))}
        </section>
      )}
      {!!p.photo_count && !p.pending && !p.ocr && !full.loading && (
        <p className="xt-hint">{ui("该条动态没有可用的图片转录。")}</p>
      )}
    </article>
  );
}

type TraceMode = "same" | "person" | "symbol" | "author";
type Trace = { post: Post; notes: Note[] };

function TracePanel({
  rows,
  post,
  current,
  symbol,
  jump,
  pick,
}: {
  rows: Post[];
  post: Post;
  current?: Note;
  symbol: string;
  jump: Jump;
  pick: (p: Post, n?: Note, s?: string) => void;
}) {
  const person = current?.person || "";
  const choices: [TraceMode, string][] = [];
  if (person && symbol) choices.push(["same", "同名同标的"]);
  if (person) choices.push(["person", "同一名称"]);
  if (symbol) choices.push(["symbol", "同合约"]);
  choices.push(["author", "同账号"]);
  const [requested, setRequested] = useState<TraceMode>("same");
  const mode = choices.find(([v]) => v === requested)?.[0] || choices[0][0];
  const [limit, setLimit] = useState(14);
  const timeline = useMemo(() => {
    const result: Trace[] = [];
    for (const item of rows) {
      const notes = item.notes.filter((n) =>
        mode === "author"
          ? false
          : mode === "same"
            ? n.person === person && n.symbol === symbol
            : mode === "person"
              ? n.person === person
              : n.symbol === symbol,
      );
      if (
        mode === "author"
          ? item.author === post.author
          : mode === "symbol"
            ? !!item.links[symbol]
            : notes.length
      )
        result.push({ post: item, notes });
    }
    return result.sort((a, b) => b.post.published - a.post.published);
  }, [mode, post.author, symbol, person, rows]);
  const title =
    mode === "same"
      ? person + " · " + base(symbol)
      : mode === "person"
        ? person
        : mode === "symbol"
          ? base(symbol)
          : "@" + post.author;
  const index = timeline.findIndex((row) => row.post.id === post.id);
  const amount = Math.max(limit, index + 3);
  const stream = useRef<HTMLDivElement>(null);
  useEffect(() => {
    stream.current
      ?.querySelector<HTMLElement>('[aria-current="true"]')
      ?.scrollIntoView({ block: "nearest" });
  }, [post.id, mode, symbol, person]);
  return (
    <aside className="xt-trace" aria-label={ui("动态时间线")}>
      <div className="xt-slim">
        <strong>
          <Waypoints size={15} />
          {ui("动态时间线")}
        </strong>
        <span>{timeline.length} {ui("帖")}</span>
      </div>
      <div className="xt-track">
        <h3>{title}</h3>
        <div className="xt-modes">
          {choices.map(([v, label]) => (
            <button
              key={v}
              aria-pressed={mode === v}
              onClick={() => {
                setLimit(14);
                setRequested(v);
              }}
            >
              {ui(label)}
            </button>
          ))}
        </div>
        {symbol && (
          <div className="xt-chart-links">
            <button type="button" onClick={() => jump(symbol, post.published)}>
              <CandlestickChart size={15} />
              {base(symbol)} {ui("发布时")}
            </button>
            {post.received > 0 && (
              <button type="button" onClick={() => jump(symbol, post.received)}>
                {ui("收录时 K 线")} <ArrowUpRight size={13} />
              </button>
            )}
          </div>
        )}
        <p>
          {mode === "same" || mode === "person"
            ? ui("姓名相同，身份未核实。")
            : mode === "symbol"
              ? ui("含正文提及和已核对的旧关联。")
              : ui("同一发布账号可能转述多人。")}
          {ui("按发布时间排列。")}
        </p>
      </div>
      <div className="xt-scroll xt-line" ref={stream}>
        {timeline.slice(0, amount).map(({ post: p, notes }) => {
          const n = notes[0];
          const values = n ? fieldSummary(n) : [];
          return (
            <button
              key={p.id}
              className="xt-point"
              aria-current={p.id === post.id}
              onClick={() => pick(p, n, mode === "symbol" ? symbol : undefined)}
            >
              <time>
                {beijingDateTime(p.published).slice(5)}{" "}
                {p.id === post.id ? (
                  <b>{ui("本帖")}</b>
                ) : p.published > post.published ? (
                  <b>{ui("后续")}</b>
                ) : null}
              </time>
              {n ? (
                <>
                  <strong>
                    {mode === "symbol" ? ui(n.actor) : ui(subject(n))} · {ui(n.action)}{" "}
                    {ui(side(n))}
                  </strong>
                  <span>
                    {values.length
                      ? values.map((f) => ui(f.label) + " " + f.value).join(" · ")
                      : n.evidence}
                  </span>
                  <small>
                    @{p.author} · {ui(n.source)}
                    {notes.length > 1 ? ui(" · " + notes.length) + ui(" 条记录") : ""}
                  </small>
                </>
              ) : (
                <>
                  <strong>
                    {mode === "symbol"
                      ? p.links[symbol]?.basis === "prior"
                        ? ui("历史图文关联")
                        : ui("文字提及")
                      : ui(postLabel(p))}
                  </strong>
                  <span>{clean(p.summary || p.title) || ui("查看图片")}</span>
                  <small>@{p.author}</small>
                </>
              )}
            </button>
          );
        })}
        {timeline.length > amount && (
          <button
            className="xt-more"
            type="button"
            onClick={() => setLimit(amount + 20)}
          >
            {ui("更多记录")}
          </button>
        )}
      </div>
    </aside>
  );
}

export default function TraderRoom({ jump, open, demo }: Props) {
  const [seed] = useState(initial);
  const [hours, setHours] = useState(seed.hours);
  const [term, setTerm] = useState("");
  const [filter, setFilter] = useState<Selection>(blank);
  const [selected, setSelected] = useState<Focus>({
    id: seed.post,
    person: "",
    asset: "",
  });
  const { data, loading, error, updated, reload } = useTraderFeed(
    hours,
    term,
    demo,
  );
  const rows = data?.items || EMPTY;
  const people = useMemo(() => menu(rows, "person"), [rows]);
  const symbols = useMemo(() => menu(rows, "symbol"), [rows]);
  const accounts = useMemo(() => menu(rows, "author"), [rows]);
  const totals = useMemo(
    () =>
      sections.map(([kind, name]) => ({
        kind,
        name,
        count: rows.filter((p) => matches(p, { ...filter, kind })).length,
      })),
    [filter, rows],
  );
  const visible = useMemo(
    () => rows.filter((p) => matches(p, filter)),
    [filter, rows],
  );
  const anchor = visible.find((p) => p.id === selected.id);
  const missingId =
    selected.id && !anchor && !loading && !!data && seed.post === selected.id;
  const active = anchor || (!missingId ? visible[0] : undefined);
  const [seen, setSeen] = useState("");
  const unread = seen
    ? Math.max(
        0,
        visible.findIndex((p) => p.id === seen),
      )
    : 0;
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!visible.length || loading || error) return;
    if (!selected.id && active) setSelected(focus(active));
    if (!seen || !visible.some((p) => p.id === seen)) setSeen(visible[0].id);
  }, [active, visible, seen, selected.id, loading, error]);

  const current =
    active?.notes.find((n) => key(n) === selected.record) ||
    active?.notes.find(
      (n) =>
        !!selected.asset &&
        n.symbol === selected.asset &&
        (!selected.person || n.person === selected.person),
    ) ||
    (!selected.asset ? active?.notes.find((n) => fits(n, filter)) : undefined);
  const symbol =
    (active && selected.asset && active.links[selected.asset]
      ? selected.asset
      : current
        ? current.symbol
        : filter.symbol || Object.keys(active?.links || {})[0]) || "";

  const navigate = useCallback((post: string, period: number) => {
    if (location.pathname.split("/")[1] !== "events") return;
    const url = new URL("/events/", location.origin);
    url.searchParams.set("view", "traders");
    if (post) url.searchParams.set("post", post);
    if (period !== 168) url.searchParams.set("hours", String(period));
    window.history.replaceState(null, "", url);
  }, []);

  function reset(next: Selection = blank, period = hours) {
    setFilter(next);
    setSelected({ id: "", person: "", asset: "" });
    setSeen("");
    navigate("", period);
  }
  function clear() {
    reset();
    setTerm("");
  }
  function pick(post: Post, n?: Note, s?: string) {
    if (!matches(post, filter)) setFilter(blank);
    setSelected(focus(post, n, s));
    if (post.id === visible[0]?.id) setSeen(post.id);
    navigate(post.id, hours);
  }
  const select = (n?: Note, symbol?: string) => {
    if (active) pick(active, n, symbol);
  };
  const custom =
    filter.person ||
    filter.symbol ||
    filter.author ||
    term ||
    filter.kind !== "all";
  const shortcuts = (field: FilterKey) => (value: string) =>
    reset({ ...filter, [field]: value });
  return (
    <section
      className="xt-room"
      aria-label={ui("X 交易员动态")}
      onKeyDown={(event) => {
        if (
          event.key === "/" &&
          !event.ctrlKey &&
          !event.metaKey &&
          !event.altKey &&
          !(
            event.target instanceof HTMLInputElement ||
            event.target instanceof HTMLTextAreaElement ||
            event.target instanceof HTMLSelectElement
          )
        ) {
          event.preventDefault();
          input.current?.focus();
        }
      }}
    >
      <div className="xt-controls">
        <div className="xt-tools">
          <label className="xt-search">
            <Search size={15} />
            <input
              type="search"
              ref={input}
              aria-label={ui("搜索交易员动态")}
              value={term}
              maxLength={80}
              placeholder={ui("搜索原帖、账号和图片文字")}
              onChange={(e) => {
                setTerm(e.target.value);
                reset(filter);
              }}
            />
            {!term && <kbd>/</kbd>}
          </label>
          <label className="xt-picker xt-period">
            <select
              aria-label={ui("动态时间范围")}
              value={hours}
              onChange={(e) => {
                const next = Number(e.target.value);
                setHours(next);
                reset(filter, next);
              }}
            >
              <option value={24}>{ui("近 24 小时")}</option>
              <option value={72}>{ui("近 3 天")}</option>
              <option value={168}>{ui("近 7 天")}</option>
              <option value={720}>{ui("近 30 天")}</option>
            </select>
            <ChevronDown size={13} />
          </label>
          <Picker
            label={ui("全部发布账号")}
            field="author"
            choice={filter.author}
            list={accounts}
            select={shortcuts("author")}
          />
          <Picker
            label={ui("全部交易员")}
            field="person"
            choice={filter.person}
            list={people}
            select={shortcuts("person")}
          />
          <Picker
            label={ui("全部合约")}
            field="symbol"
            choice={filter.symbol}
            list={symbols}
            select={shortcuts("symbol")}
          />
          <button
            className="xt-clear"
            type="button"
            onClick={clear}
            disabled={!custom}
          >
            <X size={13} />
            {ui("清除")}
          </button>
          <button
            className="xt-refresh"
            type="button"
            onClick={reload}
            aria-label={ui("刷新交易员动态")}
            disabled={loading}
          >
            <RefreshCw size={14} />
            {loading
              ? ui("更新中")
              : error
                ? ui("重试")
                : updated
                  ? labelTime(updated) + ui(" 检查")
                  : ui("刷新")}
          </button>
        </div>
        <div className="xt-group" aria-label={ui("动态分类")}>
          {totals.map((t) => (
            <button
              key={t.kind}
              type="button"
              aria-pressed={filter.kind === t.kind}
              title={
                t.kind === "position"
                  ? ui("旧帖尚无完整的动作明细，可能包含仓位或计划。")
                  : ui("按帖子计数，一条帖子可以属于多类。")
              }
              onClick={() => reset({ ...filter, kind: t.kind })}
            >
              {ui(t.name)} <b>{t.count}</b>
            </button>
          ))}
          <span>
            <UsersRound size={14} />
            {people.length} {ui("个名称 ·")} {symbols.length} {ui("个合约")}
          </span>
        </div>
      </div>
      {error && (
        <div className="xt-status" role="status">
          {ui(error)}
          {data ? ui("，上一页数据已保留") : ""}
          <button onClick={reload}>{ui("重新加载")}</button>
        </div>
      )}
      {data?.truncated && (
        <div className="xt-status" role="status">
          {ui("已到动态窗口上限。更早的内容可在全库检索中查看。")}
        </div>
      )}
      {!data || !visible.length || missingId ? (
        <div className="xt-blank">
          {missingId ? (
            <>
              <FileText size={25} />
              <h2>{ui("当前窗口未找到这条动态")}</h2>
              <button onClick={() => open("X/" + selected.id)}>
                {ui("按标识打开原帖")}
              </button>
              <button onClick={clear}>{ui("查看其他动态")}</button>
            </>
          ) : !data || loading ? (
            <>
              <RefreshCw size={23} />
              <p>{ui(error || "正在读取订阅动态…")}</p>
            </>
          ) : (
            <>
              <ListFilter size={25} />
              <h2>{ui("没有匹配的帖子")}</h2>
              <p>
                {ui("交易员、合约和动作需出现在同一条记录中。图内昵称可以通过文字检索查找。")}
              </p>
              {custom && <button onClick={clear}>{ui("清除筛选")}</button>}
            </>
          )}
        </div>
      ) : active ? (
        <div className="xt-body">
          <RowList
            rows={visible}
            selected={active.id}
            pick={(p) => pick(p)}
            notice={
              unread > 0 && (
                <button
                  type="button"
                  className="xt-unread"
                  onClick={() => pick(visible[0])}
                >
                  {ui("查看新到的")} {unread} {ui("帖 ↑")}
                </button>
              )
            }
          />
          <Detail
            key={active.id}
            demo={demo}
            p={active}
            current={current}
            filter={filter}
            symbol={symbol}
            select={select}
            open={open}
          />
          <TracePanel
            rows={rows}
            post={active}
            current={current}
            symbol={symbol}
            jump={jump}
            pick={pick}
          />
        </div>
      ) : null}
    </section>
  );
}
