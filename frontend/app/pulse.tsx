"use client";

import { ui } from "./language";
import { useLayoutEffect, useRef, useState } from "react";
import { ArrowUpRight, Unlink } from "lucide-react";
import { useFeed } from "./data";
import { beijingDateTime, labelTime } from "./time";
import { base, delta, fmt, pct, priceDigits, type Instrument, type EventItem } from "./types";
import { symbols } from "./instruments";
import { eventKey, wireEvents, when, highAttention, attentionScore, relativeTime } from "./event-timeline";
import { arrival, publisher } from "./wire-arrival";

const views = {"24h":"24h 涨跌", "5":"5 分", "15":"15 分", "60":"1 时", "240":"4 时", funding:"资金费率"} as const;
type Horizon = keyof typeof views;
type Momentum = {asof:number;items:{symbol:string;changes: Record<string,number|null>;volume_ratio:number|null}[]};


type Open = (symbol: string) => void;
type Pair = { a: string; b: string; pearson: number; beta: number; samples: number; strong: boolean };
type Move = {
  at: number;
  symbol: string;
  minutes: number;
  change_pct: number;
  peers: {
    symbol: string;
    change_pct: number;
    expected_pct: number;
    pearson: number;
    samples: number;
  }[];
};
type Scan = {
  state: "ready" | "warming" | "stale";
  generated_at: number | null;
  fit_end: number | null;
  window: number;
  min_samples: number;
  min_correlation: number;
  pairs: Pair[];
  alerts: Move[];
};
const path = "relationships/automatic";
function status(scan: Scan | null, error: string) {
  if (error) return "联动数据暂不可用";
  if (!scan) return "正在读取关联样本";
  if (scan.state === "stale") return "快照已过期，仅供回看";
  if (scan.state === "warming") return "等待连续收盘样本";
  return ui("更新于 ") + labelTime(scan.generated_at);
}
const tone = (n: number) => (n === 0 ? "" : n > 0 ? "pos" : "neg");
function Difference({ moves, open, compact = false }: { moves: Move[]; open: Open; compact?: boolean }) {
  return (
    <div className="lag-list">
      {moves
        .flatMap((move) =>
          move.peers.map((peer) => (
            <div key={move.at + move.symbol + peer.symbol}>
              <small>
                {beijingDateTime(move.at).slice(5)}　{move.minutes} {ui("分")}
              </small>
              <button onClick={() => open(move.symbol)}>
                {base(move.symbol)} <b className={tone(move.change_pct)}>{pct(move.change_pct)}</b>
              </button>
              <Unlink size={13} aria-label={ui("未跟随")} />
              <button onClick={() => open(peer.symbol)}>
                {base(peer.symbol)} <b className={tone(peer.change_pct)}>{pct(peer.change_pct)}</b>
              </button>
              {!compact && (
                <small>
                  {ui("历史估算")} {pct(peer.expected_pct)}　{ui("相关")} {fmt(peer.pearson)}　{peer.samples} {ui("组")}
                </small>
              )}
            </div>
          )),
        )
        .slice(0, compact ? 1 : 12)}
    </div>
  );
}

function useWireArrivals(events: EventItem[] | undefined) {
  const list = useRef<HTMLDivElement>(null);
  const seen = useRef<Set<string> | null>(null);
  useLayoutEffect(() => {
    // The first successful snapshot, even an empty one, is the baseline.
    if (!events) return;
    const previous = seen.current;
    if (previous && !document.hidden && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      list.current?.querySelectorAll<HTMLButtonElement>("[data-wire-key]").forEach(row => {
        if (!previous.has(row.dataset.wireKey!)) row.classList.add("wire-arrival");
      });
    }
    // Track the whole feed so switching tabs, ranking and AI edits stay quiet.
    const recent = new Set(events.map(eventKey));
    if (previous) {
      for (const key of previous) {
        if (recent.size >= 1024) break;
        recent.add(key);
      }
    }
    seen.current = recent;
  }, [events]);
  return list;
}

export function MarketPulse({
  instruments,
  clock,
  connected,
  events,
  open,
  go,
  openEvent,
}: {
  instruments: Instrument[];
  clock: number;
  connected: boolean;
  events: EventItem[] | undefined;
  open: Open;
  go: (page: string) => void;
  openEvent: (e: EventItem) => void;
}) {
  const { value, error } = useFeed<Scan>(path, 30000);
  const [category, setCategory] = useState<Horizon>("24h");
  const {value: momentum,error: momentumError} = useFeed<Momentum>("market/momentum",15000);
  const current = momentum && clock >= momentum.asof && clock - momentum.asof <= 95000;
  const short = category !== "24h" && category !== "funding";
  const bySymbol = new Map(current ? momentum.items.map(r=>[r.symbol,r]) : []);
  const active = (current ? momentum.items : []).filter(r=>r.volume_ratio!=null).sort((a,b)=>b.volume_ratio!-a.volume_ratio!)[0];
  const [hover, setHover] = useState("");
  const rates = category === "funding";
  const ranked = instruments
    .flatMap((i) => {
      const ch = i.channels[rates ? "funding-rate" : "tickers"];
      const n = short ? bySymbol.get(i.symbol)?.changes[category] :
        rates && ch?.fundingRate != null ? Number(ch.fundingRate) * 100 : rates ? null : delta(i);
      if (
        !connected ||
        !ch ||
        n == null ||
        !Number.isFinite(n) ||
        clock - ch.ts > (rates ? 180000 : 30000) ||
        clock + 1000 < ch.ts
      )
        return [];
      return [{ i, n }];
    })
    .sort((a, b) => b.n - a.n);
  const up = Math.max(0,...ranked.map(r=>r.n));
  const down = Math.max(0,...ranked.map(r=>-r.n));
  const extent = (up + down) || 1;
  const zero = up + down ? 2 + 96*up/extent : 50;
  const focus = ranked.find((r) => r.i.symbol === hover) ?? ranked[0];
  const positive = ranked.filter((r) => r.n > 0).length,
    negative = ranked.filter((r) => r.n < 0).length;
  const [channel, setChannel] = useState("焦点");
  const wireList = useWireArrivals(events);
  const stories = wireEvents(events ?? [], channel, clock);
  const center = ranked.length
    ? (ranked[Math.floor((ranked.length - 1) / 2)].n + ranked[Math.floor(ranked.length / 2)].n) / 2
    : null;
  const moves = value?.alerts || [];
  const top = value?.pairs.find((p) => p.strong);
  return (
    <div className="pulse">
      <section className="breadth">
        <div className="pulse-total">
          <h2>{ui("永续合约")}</h2>
          <span title={ui("有效合约按数值排序后的中间水平，降低个别异常值影响")}>
            {ui("中位数")} <b>{center == null ? "—" : rates ? fmt(center, 4) + "%" : pct(center)}</b>
          </span>
          <div aria-label={ui("正负分布")} className="share-rail">
            <i style={{ width: (100 * positive) / (ranked.length || 1) + "%" }} />
            <i style={{ width: (100 * negative) / (ranked.length || 1) + "%" }} />
          </div>
          <small>{rates ? ui("正费率时多头向空头支付") : short ? current ? ui("收盘至 ") + labelTime(momentum.asof) + ui(" · 北京时间") : ui("正在核对收盘行情") : ui("24 小时变动 · 等权统计")}</small>
        </div>
        <div className="pulse-controls">
          {(["24h","5","15","60","240","funding"] as Horizon[]).map(k=>
            <button key={k} aria-pressed={k===category} onClick={()=>setCategory(k)}>{ui(views[k])}</button>
          )}
          <span className="pos">
            {positive} {rates ? ui("正") : ui("涨")}
          </span>
          <span className="neg">
            {negative} {rates ? ui("负") : ui("跌")}
          </span>
          <small>
            {ranked.length}/{symbols.length} {ui("有效")}
          </small>
          {focus && (
            <span className="pulse-quote">
              {base(focus.i.symbol)}　{fmt(focus.i.channels.tickers?.last, priceDigits(focus.i))}{" "}
              <small>USDT</small>
            </span>
          )}
        </div>
        {ranked.length > 0 ? (
          <div className="spectrum" style={{"--zero": zero+"%"} as React.CSSProperties} onMouseLeave={() => setHover("")}>
            {ranked.map(({ i, n }) => (
              <button
                key={i.symbol}
                className={tone(n)}
                onClick={() => open(i.symbol)}
                onFocus={() => setHover(i.symbol)}
                onMouseEnter={() => setHover(i.symbol)}
                title={ui(i.symbol + "　" + fmt(i.channels.tickers?.last, priceDigits(i)) + " USDT")}
              >
                <span className="spectrum-bar">
                  <i
                    style={{
                      height: n ? Math.max(0.55,(Math.abs(n) / extent) * 96) + "%" : "0",
                      ...(n >= 0 ? { bottom: (100-zero)+"%" } : { top: zero+"%" }),
                    }}
                  />
                </span>
                <b>{base(i.symbol)}</b>
                <span>{rates ? fmt(n, 4) : ui(pct(n).replace("%", ""))}%</span>
              </button>
            ))}
          </div>
        ) : (
          <p className="pulse-empty">{short && momentumError ? ui("暂时无法读取分钟数据，正在重试。") : ui("等待有效报价。断连、过期或窗口不完整的合约不参与排序。")}</p>
        )}
        <div className="pulse-context">
          <div className="pulse-links">
            <button className="pulse-jump" onClick={() => go("cross")}>{ui("跨资产联动")} <ArrowUpRight size={16} /></button>
            <small>{ui(status(value, error))}</small>
            {active && connected && <button className="active-volume" onClick={()=>open(active.symbol)}
              title={ui("近 5 分钟成交量 ÷ 之前 20 分钟每 5 分钟平均数量。只计已收盘且完整的 25 根分钟线。")}>
              {ui("相对成交量最高")}　<b>{base(active.symbol)} · {fmt(active.volume_ratio)}×</b>
            </button>}
          </div>
          {moves.length ? (
            <Difference moves={moves} open={open} compact />
          ) : (
            <p>
              {top
                ? base(top.a) +
                  " / " +
                  base(top.b) +
                  ui("　相关 ") +
                  fmt(top.pearson) +
                  "　" +
                  top.samples +
                  ui(" 组")
                : ui("暂无强关联合约")}
            </p>
          )}
        </div>
      </section>
      <aside className="news-wire">
        <header>
          <h2>{ui("全球事件")}</h2>
          <button onClick={() => go("events")}>{ui("事件中心 ↗")}</button>
        </header>
        <nav>
          {["焦点", "最新", "刚收录", "X 订阅", "高关注", "日程"].map((k) => (
            <button key={k} title={k==="高关注"?(ui("近 24 小时内至少 ") + (attentionScore) + ui(" 分的消息")):k==="刚收录"?ui("按服务器收到消息的时间排序"):k==="最新"?ui("按发布时间排序"):undefined} aria-pressed={k === channel} onClick={() => setChannel(k)}>
              {ui(k)}
            </button>
          ))}
        </nav>
        <div key={channel} className="wire-scroll" ref={wireList}>
          {stories.slice(0, 30).map((e) => {
            const timing=arrival(e), receipt=channel==="刚收录";
            const stamp=receipt && e.received?e.received:when(e);
            return (
            <button className="wire-line" key={eventKey(e)} data-wire-key={eventKey(e)}
              onAnimationEnd={ev => {
                if (ev.animationName === "wire-arrive") ev.currentTarget.classList.remove("wire-arrival");
              }}
              onClick={() => openEvent(e)}>
              <time title={ui(timing.title||beijingDateTime(stamp,true))}>
                {beijingDateTime(stamp).slice(0,10)===beijingDateTime(clock).slice(0,10)?labelTime(stamp):beijingDateTime(stamp).slice(5,16)}
                <small data-late={timing.late}>{e.scheduled ? ui(relativeTime(when(e), clock)) : timing.late ? ui(timing.delay)+ui("后收录"):receipt ? ui("收录时间") : e.source==="X"?ui("X 订阅"): e.source==="News"?ui(e.ai?.news_kind||"新闻"):ui("公告")}</small>
              </time>
              <span>
                <small>{publisher(e)}{receipt && timing.lag!==null?ui(" · "+labelTime(e.published))+ui(" 发布"):""}</small>
                {e.ai?.summary || e.title}
              </span>
              <b data-major={highAttention(e)}>
                {e.ai?.score
                  ? ui(e.ai.score + "/5")
                  : e.ai_pending
                    ? ui("待评")
                    : e.importance
                      ? ui("关注 ") + e.importance
                      : "—"}
              </b>
            </button>
          )})}
          {!stories.length && <p className="empty">{channel==="高关注"?(ui("近 24 小时暂无 ") + (attentionScore) + ui(" 分及以上事件")):ui("当前频道暂无记录")}</p>}
        </div>
      </aside>
    </div>
  );
}

function PairMap({
  pairs,
  selected,
  pick,
  open,
}: {
  pairs: Pair[];
  selected: Pair;
  pick: (p: Pair) => void;
  open: Open;
}) {
  // Show the strongest neighbours around the selected pair, never fill data gaps with zero.
  const axes = [...new Set([selected.a, selected.b, ...pairs.flatMap((p) => [p.a, p.b])])].slice(0, 7);
  const lookup = new Map<string, Pair>();
  for (const p of pairs) {
    lookup.set(p.a + "|" + p.b, p);
    lookup.set(p.b + "|" + p.a, p);
  }
  const axisName = (s: string) => (base(s).length > 6 ? base(s).slice(0, 5) + "…" : base(s));
  return (
    <section className="pair-map" aria-label={ui("合约相关矩阵")}>
      <header>
        <h3>{ui("收益相关矩阵")}</h3>
        <small>
          {ui("反向")} <i /> {ui("同向")}
        </small>
      </header>
      <div
        className="matrix-grid"
        style={{ gridTemplateColumns: "64px repeat(" + axes.length + ",minmax(0,1fr))" }}
      >
        <small>r</small>
        {axes.map((s) => (
          <small key={s} title={base(s)}>
            {ui(axisName(s))}
          </small>
        ))}
        {axes.flatMap((a) => [
          <small key={a} title={base(a)}>
            {ui(axisName(a))}
          </small>,
          ...axes.map((b) => {
            const row = lookup.get(a + "|" + b);
            if (!row)
              return (
                <span key={a + b} className="matrix-empty">
                  {a === b ? "·" : "—"}
                </span>
              );
            const active = row === selected;
            const pct = Math.round(12 + Math.abs(row.pearson) * 75);
            const color = row.pearson < 0 ? "#b85b32" : "#1569bc";
            const title =
              base(a) + " / " + base(b) + " · r " + fmt(row.pearson, 3) + " · " + row.samples + " 组";
            return (
              <button
                type="button"
                key={a + b}
                title={title}
                aria-label={title}
                onClick={() => pick(row)}
                aria-pressed={active}
                style={{
                  background: "color-mix(in srgb," + color + " " + pct + "%,var(--paper))",
                  color: pct >= 68 ? "white" : undefined,
                }}
              >
                {row.pearson.toFixed(2).replace(/^(-?)0\./, "$1.")}
              </button>
            );
          }),
        ])}
      </div>
      <div className="pair-detail">
        <strong>
          <button onClick={() => open(selected.a)}>{base(selected.a)}</button> /{" "}
          <button onClick={() => open(selected.b)}>{base(selected.b)}</button>
        </strong>
        <span>
          r {fmt(selected.pearson, 3)} · β {fmt(selected.beta, 2)} · {selected.samples} {ui("组")}
        </span>
      </div>
      <p>
        {selected.strong ? ui("两个子窗口均通过强关联检查。") : ui("未通过强关联检查。")}
        {ui("样本内")} {base(selected.a)} {ui("变动 +1% 时，")}{base(selected.b)} {ui("的线性估计变化约")} {pct(selected.beta)}{ui("。 矩阵展示当前筛选中至多七个合约，横线表示无匹配样本。")}
      </p>
    </section>
  );
}

export function LinkMonitor({ open }: { open: Open }) {
  const { value, error } = useFeed<Scan>(path, 30000);
  const [focus, setFocus] = useState("");
  const [strong, setStrong] = useState(false);
  const [sorting, setSorting] = useState("相关强度");
  const [sign, setSign] = useState("全部方向");
  const pairs =
    value?.pairs.filter((p) => (!focus || p.a === focus || p.b === focus) && (!strong || p.strong)) || [];
  const visible = pairs
    .filter((p) => sign === "全部方向" || (sign === "同向" ? p.pearson > 0 : p.pearson < 0))
    .sort((a, b) =>
      sorting === "样本数" ? b.samples - a.samples : Math.abs(b.pearson) - Math.abs(a.pearson),
    );
  const best = visible[0];
  const [pair, setPair] = useState("");
  const selectPair = (p: Pair) => setPair(p.a + "|" + p.b);
  const selected = visible.find((p) => p.a + "|" + p.b === pair) || best;
  const moves = (value?.alerts || []).filter(
    (a) => !focus || a.symbol === focus || a.peers.some((p) => p.symbol === focus),
  );
  return (
    <section className="links-board panel">
      <div className="link-tools">
        <h2>{ui("自动关联")}</h2>
        <span role="status">{ui(status(value, error))}</span>
        <select aria-label={ui("关联合约")} value={focus} onChange={(e) => setFocus(e.target.value)}>
          <option value="">{ui("全部合约")}</option>
          {symbols.map((s) => (
            <option key={s} value={s}>
              {base(s)}
            </option>
          ))}
        </select>
        <select aria-label={ui("相关方向")} value={sign} onChange={(e) => setSign(e.target.value)}>
          {["全部方向", "同向", "反向"].map((s) => (
            <option key={s} value={s}>{ui(s)}</option>
          ))}
        </select>
        <select aria-label={ui("排序方式")} value={sorting} onChange={(e) => setSorting(e.target.value)}>
          <option value={"相关强度"}>{ui("相关强度")}</option>
          <option value={"样本数"}>{ui("样本数")}</option>
        </select>
        <label>
          <input type="checkbox" checked={strong} onChange={(e) => setStrong(e.target.checked)} /> {ui("仅强关联")}
        </label>
      </div>
      {value && (
        <p>
          {ui("最近")} {value.window} {ui("分钟 至少")} {value.min_samples} {ui("组 强关联 |r| ≥")} {value.min_correlation}
          {ui("，前后半窗同向且 |r| ≥ 0.45 样本截止")} {value.fit_end ? beijingDateTime(value.fit_end) : "—"}{" "}
          {ui("北京时间")}
        </p>
      )}
      <div className="link-snapshot">
        <span>
          {ui("筛选内配对")}<b>{visible.length}</b>
        </span>
        <span>
          {ui("强关联")}<b>{visible.filter((p) => p.strong).length}</b>
        </span>
        <span>
          {sorting === "样本数" ? ui("样本最多") : ui("关联最强")}
          <b>{best ? base(best.a) + " / " + base(best.b) : "—"}</b>
        </span>
        <span>
          {ui("相关系数 r")}<b className={tone(best?.pearson || 0)}>{fmt(best?.pearson, 3)}</b>
        </span>
        <span>
          {ui("未跟随事件")}<b>{moves.length}</b>
        </span>
      </div>
      <div className="link-columns">
        <div className="pair-list">
          <div className="pair-row">
            <span>{ui("合约 A / B")}</span>
            <span>{ui("收益相关")}</span>
            <span title={ui("A 每变动 1%，历史上 B 的线性回归变化幅度")}>β</span>
            <span>{ui("样本")}</span>
          </div>
          {visible.map((p) => (
            <div className="pair-row" data-selected={selected === p} key={p.a + p.b}>
              <div>
                <button onClick={() => open(p.a)}>{base(p.a)}</button> /{" "}
                <button onClick={() => open(p.b)}>{base(p.b)}</button>
              </div>
              <button
                aria-label={ui("分析 ") + base(p.a) + ui(" 和 ") + base(p.b)}
                aria-pressed={selected === p}
                onClick={() => selectPair(p)}
                className={"pair-meter " + tone(p.pearson)}
              >
                <i
                  style={{
                    width: Math.abs(p.pearson) * 50 + "%",
                    ...(p.pearson < 0 ? { right: "50%" } : { left: "50%" }),
                  }}
                />
                {fmt(p.pearson, 3)}
              </button>
              <span>{fmt(p.beta, 2)}</span>
              <span>{p.samples}</span>
            </div>
          ))}
          {!visible.length && <p>{ui("当前筛选下暂无足够样本。可取消「仅强关联」检查其他配对。")}</p>}
        </div>
        <div className="pair-context">
          {selected && <PairMap pairs={visible} selected={selected} pick={selectPair} open={open} />}
          <h3>{ui("异动后未跟随")}</h3>
          {moves.length ? <Difference moves={moves} open={open} /> : <p>{ui("暂无同窗未跟随记录")}</p>}
          <small>{ui("按历史联动估算同期变化，实际偏离可能持续。点合约可检查最新 K 线。")}</small>
        </div>
      </div>
    </section>
  );
}
