"use client";
import { ui } from "./language";
import { beijingDateTime, labelTime } from "./time";
import { useState, useRef, useMemo, useEffect } from "react";
import {
  ChartCandlestick,
  ChartNoAxesCombined,
  SlidersHorizontal,
  Maximize2,
  Minimize2,
  ArrowUpRight,
} from "lucide-react";
import { Help } from "./help";
import {
  StudyControls,
  type StudyOptions,
  type StudyData,
} from "./chart-options";
import { LiquidationHeatmap } from "./liquidation-heatmap";
import { Chart, LiveChart } from "./chart";
import { postBasis } from "./x-contracts";
import { Spark } from "./markets";
import { ContractPicker } from "./contract-picker";
import { OrderTicket } from "./order-ticket";
import { ContractWatch } from "./contract-watch";
import { type Depth, type Tape, useFeed, compact, mergePrints } from "./data";
import { PersonalAccount, type AccountView } from "./personal-account";
import { isContractBase } from "./instruments";
import {
  type Instrument,
  type Series,
  type AlertItem,
  type EventItem,
  base,
  fmt,
  delta,
  pct,
  priceDigits,
} from "./types";
import type { ChartPlan } from "./ai-overlay";
import type { StreamReport } from "./stream-timing";
import { DepthTiming } from "./depth-timing";
const lowerTabs = ["我的持仓", "账户余额", "信号", "相关消息", "合约切换", "数据质量"] as const;
export type LowerTab = typeof lowerTabs[number];

type Props = {
  lower: LowerTab;
  setLower: (v: LowerTab) => void;
  timings: StreamReport | null;
  ticket: import("./ai-overlay").TicketDraft|null; consumed:()=>void;
  aiPlan: ChartPlan | null;
  fastBook: Pick<Depth,"symbol"|"book"|"received"> | null;
  tape: Tape | null;
  clearAiPlan: () => void;
  recompute:()=>void;
  symbol: string;
  instruments: Instrument[];
  frame: string;
  series: Series | null;
  light: boolean;
  quality: string;
  clock: number;
  side: boolean;
  width: number;
  split: "rows" | "columns";
  study: StudyOptions;
  setStudy: (o: StudyOptions) => void;
  resize: (v: number) => void;
  alerts: AlertItem[];
  anchor: number | null;
  layout: () => void;
  select: (s: string) => void;
  setFrame: (v: string) => void;
  go: (s: string) => void;
  clearAnchor: () => void;
};
function InfoStat({
  name,
  value,
  tip,
}: {
  name: string;
  value: string;
  tip?: string;
}) {
  return (
    <div className="strip-stat">
      <Help term={name} context={tip}>
        <small>{ui(name)}</small>
        <b>{value}</b>
      </Help>
    </div>
  );
}
export function Sizing({ item }: { item?: Instrument }) {
  const [entry, setEntry] = useState(""),
    [stop, setStop] = useState(""),
    [budget, setBudget] = useState("");
  const [fee, setFee] = useState("0"),
    [slip, setSlip] = useState("0"),
    [funding, setFunding] = useState("0"),
    [leverage, setLeverage] = useState("");
  const tick = item?.channels.tickers,
    reg = item?.channels.instruments,
    price = entry === "" ? Number(tick?.last) : Number(entry);
  const distance = Math.abs(price - Number(stop)),
    mult = Number(reg?.ctVal),
    lot = Number(reg?.lotSz);
  const assumptions = [fee, slip, funding].map(Number);
  const estimatedCost =
    ((price + Number(stop)) * (Number(fee) + Number(slip)) +
      price * Number(funding)) /
    10000;
  const ready =
    assumptions.every((n) => Number.isFinite(n) && n >= 0) &&
    price > 0 &&
    Number(stop) > 0 &&
    distance > 0 &&
    Number(budget) > 0 &&
    mult > 0 &&
    lot > 0 &&
    isContractBase(item?.symbol || "", reg?.ctValCcy);
  const size = ready
    ? Math.floor(Number(budget) / ((distance + estimatedCost) * mult * lot)) *
      lot
    : null;
  return (
    <div className="sizing">
      <h2>{ui("按止损估算数量")}</h2><small>{ui("用最大可承受亏损和止损距离反推数量，仅供试算。")}</small>
      <small>{ui("线性永续 ·")} {base(item?.symbol || "")}/USDT</small>
      <label>
        {ui("参考入场价")} <span>USDT</span>
        <input
          type="number"
          min="0"
          step="any"
          placeholder={fmt(tick?.last, priceDigits(item))}
          value={entry}
          onChange={(e) => setEntry(e.target.value)}
        />
      </label>
      <label>
        {ui("保护止损价")} <span>USDT</span>
        <input
          type="number"
          min="0"
          step="any"
          placeholder={ui("输入价格")}
          value={stop}
          onChange={(e) => setStop(e.target.value)}
        />
      </label>
      <label>
        {ui("风险预算")} <span>USDT</span>
        <input
          type="number"
          min="0"
          step="any"
          placeholder={ui("输入金额")}
          value={budget}
          onChange={(e) => setBudget(e.target.value)}
        />
      </label>
      <details className="plan-costs">
        <summary>{ui("费用与保证金假设")}</summary>
        {(
          [
            ["单边手续费 (bp)", fee, setFee],
            ["单边滑点 (bp)", slip, setSlip],
            ["持有期资金成本 (bp)", funding, setFunding],
            ["计划杠杆 (倍)", leverage, setLeverage],
          ] as const
        ).map(([label, val, set]) => (
          <label key={label}>
            {ui(label)}
            <input
              type="number"
              min={set === setLeverage ? 1 : 0}
              step="any"
              value={val}
              onChange={(e) => set(e.target.value)}
            />
          </label>
        ))}
        <small>
          {ui("费用与滑点按入场、止损两侧名义额估算。资金成本按入场额计，初始保证金按输入杠杆估算。")}
        </small>
      </details>
      <div className="sizing-result">
        <small>{ui("预算内合约数量")}</small>
        <strong>
          {fmt(size, Math.max(0, Math.ceil(-Math.log10(lot))))} <small>{base(item?.symbol || "")}</small>
        </strong>
      </div>
      <div className="detail-meta">
        {ui("每单位")} {fmt(reg?.ctVal, 4)} {String(reg?.ctValCcy || "—")}
        {ui("，按交易所步长向下取整。")}
        {size != null && (
          <div>
            {ui("名义价值")} {fmt(size * mult * price)} {ui("USDT · 止损距离")}{" "}
            {fmt((distance / price) * 100)}%
            {Number(leverage) >= 1
              ? ui(" · 估算初始保证金 ") +
                fmt((size * mult * price) / Number(leverage)) +
                " USDT"
              : ""}
          </div>
        )}
      </div>
    </div>
  );
}
function bookTime(ts: number | null | undefined) {
  return ts && Number.isFinite(ts) ? labelTime(ts)+"."+String(ts % 1000).padStart(3,"0") : "—";
}

function age(clock: number, ts: number | undefined) {
  if(!ts || !clock) return "—";
  const elapsed = clock - ts;
  if (elapsed < -1000) return "时钟异常";
  if (elapsed < 0) return "刚刚";
  return elapsed < 1000 ? Math.round(elapsed)+" ms" : (elapsed/1000).toFixed(1)+ui(" 秒");
}

function activeBook(clock:number, fast:Props["fastBook"], snapshot:Depth|null|undefined) {
  if (!fast || clock - fast.book.ts < -1000 || clock - fast.book.ts >= 2500) return null;
  if (!snapshot || snapshot.book.ts <= fast.book.ts || snapshot.book.ts > clock+1000) return fast;
  // An HTTP snapshot can narrowly beat the next socket frame. Prefer its
  // fresher levels without alternating the whole column between 5 and 12.
  const { asks, bids, ts } = snapshot.book;
  return {symbol:snapshot.symbol,received:snapshot.received,book:{asks:asks.slice(0,5),bids:bids.slice(0,5),ts}};
}

function OrderBook({
  showQuality,
  synced,
  tape,
  pick,
  clock,
  error,
  d,
  fast,
  quote,
  digits,
}: {
  showQuality: () => void;
  synced: boolean;
  tape: Tape | null;
  pick?: (price: number, ts: number) => void;
  clock: number;
  error: string;
  d: Depth | null | undefined;
  fast: Pick<Depth,"symbol"|"book"|"received"> | null;
  quote: unknown;
  digits: number;
}) {
  const [tab, setTab] = useState("订单簿");
  const sides = (levels: number[][] = []) => {
    let total = 0;
    return levels.map(([px, sz]) => ({ px, sz, total: (total += sz) }));
  };
  const [full, setFull] = useState(false);
  const live = full ? null : activeBook(clock, fast, d);
  const source = live || d;
  const trades = useMemo(() => tape ? mergePrints(d?.trades || [], tape.items) : d?.trades || [], [d,tape]);
  const streaming = !!tape && trades[0]?.id===tape.items[0]?.id && clock-tape.received < 6000;
  const sourceTime = tab === "订单簿" ? source?.book.ts : trades[0]?.ts;
  const freshPrice = source && clock-source.book.ts>=-1000 && clock-source.book.ts<2500;
  const asks = sides(source?.book.asks),
    bids = sides(source?.book.bids),
    max = Math.max(asks.at(-1)?.total || 0, bids.at(-1)?.total || 0, 1);
  function levels(rows: typeof asks, side: string) {
    return rows.map((r) => (
      <div className={"book-row " + side} key={r.px}>
        <i style={{ width: (r.total / max) * 100 + "%" }} />
        <b>{pick && freshPrice && source ?
          <button type="button" className="book-pick" title={ui("仅填入限价，不提交委托")}
            aria-label={ui("填入限价 ")+r.px}
            onClick={()=>pick(r.px,source.book.ts)}>{fmt(r.px, digits)}</button> :
          fmt(r.px,digits)}</b>
        <span>{compact(r.sz)}</span>
        <span>{compact(r.total)}</span>
      </div>
    ));
  }
  const totalDepth = (bids.at(-1)?.total ?? 0) + (asks.at(-1)?.total ?? 0);
  const buyShare =
    totalDepth > 0 ? (100 * (bids.at(-1)?.total ?? 0)) / totalDepth : null;
  const spread = asks.length && bids.length ? asks[0].px - bids[0].px : null;
  function prints(limit: number) {
    return trades.slice(0, limit).map((r) => (
      <div className="book-row" key={r.id}>
        <b className={r.side === "buy" ? "pos" : "neg"}>{fmt(r.px, digits)}</b>
        <span>{compact(r.sz)}</span>
        <span title={bookTime(r.ts)+ui(" 北京时间")}>{labelTime(r.ts)}</span>
      </div>
    ));
  }
  return (
    <section className="book">
      <div className="desk-tabs">
        {["订单簿", "最新成交"].map((k) => (
          <button
            key={k}
            aria-pressed={tab === k}
            className={tab === k ? "active" : ""}
            onClick={() => setTab(k)}
          >
            {ui(k)}
          </button>
        ))}
      </div>
      {tab === "订单簿" && <button className="utility" onClick={()=>setFull(!full)}>
        {full ? ui("12 档快照 · 切换高速") : live ? ui("高速 5 档 · 展开 12 档") : ui("使用 12 档快照 · 自动恢复高速")}
      </button>}
      <div className="book-labels">
        <span>{ui("价格 (USDT)")}</span>
        <span>{ui("数量 (")}{base(source?.symbol || tape?.symbol || "")})</span>
        <span>{tab === "订单簿" ? ui("累计 (") + base(source?.symbol || "") + ")" : ui("时间（北京时间）")}</span>
      </div>
      {tab === "订单簿" ? (
        <>
          {levels([...asks].reverse(), "ask")}
          <div className="midprice">
            <span>
              {fmt(quote, digits)} <small>USDT</small>
            </span>
            <span className="book-spread">
              {ui("价差")} <b>{fmt(spread, digits)}</b>
            </span>
          </div>
          {levels(bids, "bid")}
        </>
      ) : (
        prints(24)
      )}
      {tab === "订单簿" && buyShare != null && (
        <div className="depth-share" aria-label={ui("买卖盘数量比")}>
          <span>{ui("买")} {fmt(buyShare, 1)}%</span>
          <span>{ui("卖")} {fmt(100 - buyShare, 1)}%</span>
          <div>
            <i style={{ width: buyShare + "%" }} />
          </div>
        </div>
      )}
      <div className="book-foot">
        <span>{sourceTime ? ui("Binance · " + bookTime(sourceTime)) + ui(" 北京时间") : ui("等待 Binance 快照")}</span>
        {tab==="最新成交" && <span>{streaming?ui("聚合成交 · 最近 24 笔"):ui("成交快照")}</span>}
        {sourceTime && <button className="book-timing" type="button" aria-label={ui("查看盘口延迟")}
          onClick={showQuality} title={synced?ui("含估算的网络单程耗时，点击查看分段延迟"):ui("尚未校时，暂不含终端网络用时")}>
          <span>{tab==="订单簿" ? ui("盘口") : ui("最近成交")}{ui("距今")} {ui(age(clock,sourceTime))}
            {clock - sourceTime >= 2500 && tab==="订单簿" ? ui(" · 陈旧") : ""}
          </span><b>{ui("延迟 ↘")}</b>
        </button>}
        {error && (!live || tab!=="订单簿") && <span>{ui(error)}</span>}
      </div>
      {tab === "订单簿" && live && !!trades.length && (
        <div className="tape-peek" aria-label={ui("最近聚合成交")}>
          <button type="button" onClick={()=>setTab("最新成交")} title={ui("绿色为主动买入，红色为主动卖出。点击查看更多成交")}>
            <b>{streaming?ui("聚合成交"):ui("成交快照")} ↗</b>
            <span>{ui("距今")} {ui(age(clock, trades[0].ts))}</span>
          </button>
          <div className="book-labels">
            <span>{ui("价格")}</span><span>{ui("数量 (")}{base(source?.symbol || tape?.symbol || "")})</span><span>{ui("北京时间")}</span>
          </div>
          {prints(7)}
        </div>
      )}
    </section>
  );
}
export default function Contract(p: Props) {
  const [feedback, setFeedback] = useState("");
  async function ack(id: string) {
    try {
      const res = await fetch(
        "/api/v1/alerts/" + encodeURIComponent(id) + "/ack",
        { method: "POST" },
      );
      if (!res.ok) throw Error();
      setFeedback("已标记为已读");
    } catch {
      setFeedback("未能保存");
    }
  }
  const [line, setLine] = useState(false),
    [tab, setTab] = useState("图表");
  const { lower, setLower } = p;
  const ma=p.study.ma!==false;
  const [protection, setProtection] = useState({stop:"",take:""});
  const [ordering,setOrdering] = useState(true);
  const pickPrice = useRef<((px:number,ts:number)=>void) | null>(null);
  const [expanded,setExpanded] = useState(false);
  const reading = expanded && (tab==="图表" || tab==="清算热力图");
  function showOrder() {
    setExpanded(false);
    if (!p.side) p.layout();
    setOrdering(true);
  }
  useEffect(()=>{if(p.ticket){setExpanded(false);setOrdering(true);setTab("图表");}},[p.ticket]);
  const accountPanel = useRef<HTMLElement>(null);
  const account = useFeed<AccountView>("personal/account", 2000);
  const snapshot = account.value;
  const currentPositions = useMemo(() =>
    !p.anchor && !account.error && (snapshot?.state === "rest" || snapshot?.state === "live")
      ? snapshot.account?.positions.filter(row => row.instId === p.symbol) : undefined,
    [p.anchor, p.symbol, snapshot, account.error]);
  useEffect(() => { if (p.aiPlan) setTab("图表"); }, [p.aiPlan]);
  const PriceChart = p.anchor ? Chart : LiveChart;
  const related = useFeed<{items: EventItem[]}>(
    lower === "相关消息" ? "events?symbol=" + encodeURIComponent(p.symbol) : null,
    15000,
  );
  const { study, setStudy } = p;
  const [toolsOpen, setToolsOpen] = useState(false);
  const studyPath =
    "market/studies?" +
    new URLSearchParams({
      symbol: p.symbol,
      frame: p.frame,
      ...(p.anchor ? { at: String(p.anchor), period: String(study.period) } : { markers_only:"true" }),
    });
  const studies = useFeed<StudyData>(
    tab === "图表" && (study.markers || study.signals || (p.anchor && (study.overlay || study.oscillator)))
      ? studyPath
      : null,
    p.frame === "1s" && !p.anchor ? 2000 : 20000,
  );
  const item = p.instruments.find((i) => i.symbol === p.symbol),
    ch = item?.channels || {},
    tick = ch.tickers,
    fund = ch["funding-rate"],
    change = delta(item),
    digits = priceDigits(item);
  const { value: d, error } = useFeed<Depth>(
    "market/depth?symbol=" + p.symbol,
    1000,
    true,
  );
  const past = useFeed<Series>(
    p.anchor
      ? "market/window?symbol=" +
          p.symbol +
          "&at=" +
          p.anchor +
          "&frame=" +
          p.frame
      : null,
    60000,
  );
  const { value: reaction } = useFeed<{
    returns: Record<string, number | null>;
  }>(
    p.anchor ? "events/reaction?symbol=" + p.symbol + "&at=" + p.anchor : null,
  );
  const { value: derivs } = useFeed<
    { name: string; payload: Record<string, number> }[]
  >(tab === "衍生数据" ? "market/derivatives?symbol=" + p.symbol : null);
  const series = p.anchor ? past.value : p.series;
  const due = fund?.fundingTime
    ? Math.max(0, (Number(fund.fundingTime) - p.clock) / 1000)
    : null;
  const interval =
    fund?.nextFundingTime && fund.fundingTime
      ? (Number(fund.nextFundingTime) - Number(fund.fundingTime)) / 3600000
      : null;
  const countdown =
    due == null
      ? "—"
      : [
          Math.floor(due / 3600),
          Math.floor((due % 3600) / 60),
          Math.floor(due % 60),
        ]
          .map((n) => String(n).padStart(2, "0"))
          .join(":");
  const ctx = "Binance · " + p.symbol + " · ";
  return (
    <div className="contract">
      <div className="contract-strip">
        <ContractPicker symbol={p.symbol} quality={p.quality} instruments={p.instruments} select={p.select}/>
        <div className={"strip-price " + ((change ?? 0) < 0 ? "neg" : "pos")}>
          <strong>{fmt(tick?.last, digits)}</strong>
          <small>{pct(change)}</small>
        </div>
        <InfoStat
          name="指数价格"
          value={fmt(d?.idx.price, digits)}
          tip={ctx + "指数 · " + labelTime(d?.idx.ts) + " 北京时间"}
        />
        <InfoStat
          name="标记价格"
          value={fmt(ch["mark-price"]?.markPx, digits)}
          tip={
            ctx +
            "未实现盈亏参考价 · USDT · " +
            labelTime(ch["mark-price"]?.ts) +
            " 北京时间"
          }
        />
        <InfoStat
          name={ui("资金费率 (") + (interval == null ? "—" : Number(interval.toFixed(2))) + ui("h) / 倒计时")}
          value={
            (fund?.fundingRate != null
              ? fmt(Number(fund.fundingRate) * 100, 5) + "%"
              : "—") +
            " / " +
            countdown
          }
          tip={
            ctx +
            "正费率表示多头向空头支付。下次结算 " +
            labelTime(Number(fund?.fundingTime)) +
            " 北京时间"
          }
        />
        <InfoStat
          name="24h 最低 / 最高"
          value={fmt(tick?.low24h, digits) + " / " + fmt(tick?.high24h, digits)}
          tip={ctx + "过去 24 小时成交价范围 · USDT"}
        />
        <InfoStat
          name="市场持仓量 (USDT)"
          value={compact(ch["open-interest"]?.oiUsd)}
          tip={
            ctx +
            "未平仓美元名义金额；原始数量 " +
            fmt(ch["open-interest"]?.oi, 0)
          }
        />
        <InfoStat
          name={ui("24h 成交量 (") + base(p.symbol) + ")"}
          value={compact(tick?.vol24h)}
          tip={ctx + "合约基础资产数量"}
        />
      </div>
      <div
        data-reading={reading}
        className={"contract-grid " + p.split + " " + (!p.side ? "wide" : "")}
      >
        <section className="candle-pane">
          <div className="desk-tabs">
            {["图表", "清算热力图", "合约资料", "技术指标", "衍生数据"].map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                aria-pressed={tab === t}
                className={tab === t ? "active" : ""}
              >
                {ui(t)}
              </button>
            ))}
            <ContractWatch key={p.symbol} symbol={p.symbol} />
            {!p.anchor && <button className="order-shortcut" aria-pressed={ordering && p.side} onClick={showOrder}>{ui("下单")}</button>}
            <button className="push-right" onClick={() => {
              setLower("我的持仓");
              accountPanel.current?.scrollIntoView({ block: "start" });
            }}>{ui("我的账户")}</button>
            {(tab==="图表" || tab==="清算热力图") && <button
              type="button" aria-pressed={reading} aria-label={reading?ui("恢复常规布局"):ui("展开图表")}
              title={reading?ui("恢复盘口和下单栏"):ui("暂时收起盘口和下单栏，展开全部图层")}
              onClick={()=>setExpanded(v=>!v)}>
              {reading?<Minimize2 size={16}/>:<Maximize2 size={16}/>}
            </button>}
            {!reading && <button
              aria-label={ui("切换风险侧栏")}
              onClick={p.layout}
            >
              <SlidersHorizontal size={16} />
            </button>}
          </div>
          {tab === "图表" ? (
            <>
              <div className="trade-toolbar">
                <div className="bar-periods" role="group" aria-label={ui("K 线周期")}>
                  {[
                    ["1s", "1秒"],
                    ["1m", "1分"],
                    ["5m", "5分"],
                    ["15m", "15分"],
                    ["1h", "1小时"],
                    ["4h", "4小时"],
                    ["1d", "1日"],
                  ].map(([v, l]) => (
                    <button
                      aria-pressed={p.frame === v}
                      className={p.frame === v ? "on" : ""}
                      key={v}
                      onClick={() => p.setFrame(v)}
                    >
                      {ui(l)}
                    </button>
                  ))}
                </div>
                <div
                  className="chart-actions"
                  role="group"
                  aria-label={ui("图表工具")}
                >
                  {!p.anchor && <button className="ai-explain" onClick={()=>window.dispatchEvent(new Event("atlas-explain"))}>{ui("AI 解图")}</button>}
                  <button
                    onClick={() => setLine(!line)}
                    aria-label={ui("切换图表类型")}
                  >
                    {line ? (
                      <ChartNoAxesCombined size={16} />
                    ) : (
                      <ChartCandlestick size={16} />
                    )}
                  </button>
                  <button title={ui("显示收盘价简单均线，可在指标设置中修改周期和线条")} aria-pressed={ma} onClick={() => setStudy({...study,ma:!ma})}>
                    MA
                  </button>
                  <button type="button" className="story-flag" aria-pressed={study.markers}
                    title={ui("标记已关联事件，点对应 K 线阅读详情")}
                    onClick={()=>setStudy({...study,markers:!study.markers})}>{ui("事件")}</button>
                  <button type="button" aria-pressed={!!study.signals}
                    title={ui("放量要求量比至少 3.5 倍、实体至少 0.65 ATR，同合约冷却 10 分钟")}
                    onClick={()=>setStudy({...study,signals:!study.signals})}>{ui("技术信号")}</button>
                  <button
                    aria-expanded={toolsOpen}
                    onClick={() => setToolsOpen(!toolsOpen)}
                  >
                    {ui("指标设置")}
                  </button>
                </div>
              </div>
              {toolsOpen && <StudyControls opts={study} change={setStudy} light={p.light} />}
              {studies.error && <small role="status">{ui(studies.error)}</small>}
              {p.anchor && (
                <div className="anchor-line">
                  {ui("事件定位")}　{beijingDateTime(p.anchor)} {ui("北京时间")}　
                  {Object.entries(reaction?.returns || {}).map(([k, v]) => (
                    <small key={k}>
                      +{ui(k)}m {pct(v)}　
                    </small>
                  ))}
                  　<button onClick={p.clearAnchor}>{ui("返回实时")}</button>
                </div>
              )}
              {p.aiPlan && <div className="ai-chart-caption" role="status">
                <span>{p.aiPlan.recomputed?ui("图层已重算 · 原答复未更新"):ui("AI 结构")} · {p.frame} · {p.aiPlan.annotations.length} {ui("处")}
                  {p.aiPlan.status === "stale" ? ui(" · 历史快照") : p.aiPlan.status === "insufficient" ? ui(" · 连续收盘数据不足") : ""}
                  　{beijingDateTime(p.aiPlan.asof_ms)} {ui("北京时间")}</span>
                {p.aiPlan.last_closed_ms!=null && series?.bars.some(bar=>bar.closed && bar.ts>p.aiPlan!.last_closed_ms!) &&
                  <strong>{ui("已有新收盘")}</strong>}
                {!!(p.aiPlan.layers?.length || p.aiPlan.annotations.length) &&
                  <button onClick={p.recompute} title={ui("用最新的连续收盘数据更新现有图层，不重新提问")}>{ui("重算图层")}</button>}
                <button onClick={p.clearAiPlan}>{ui("清除 AI 标注")}</button>
              </div>}
              <PriceChart aiPlan={p.aiPlan} timingClock={!p.anchor && !["连接中断","行情读取失败"].includes(p.quality) ? p.clock : undefined} key={p.symbol + "/" + p.frame}
                protection={p.anchor ? undefined : protection}
                onProtection={p.anchor ? undefined : v => {setProtection(v);showOrder()}}
                priceAlerts={!p.anchor}
                latestPrice={tick?.last == null ? null : Number(tick.last)}
                tickSize={Number(ch.instruments?.tickSz) || 10 ** -digits}
                positions={currentPositions}
                bars={series?.bars || []}
                light={p.light}
                line={line}
                symbol={p.symbol}
                frame={p.frame}
                digits={digits}
                study={study}
                studies={studies.value}
                averages={ma}
                anchor={p.anchor}
              />
              {!p.anchor &&
                p.frame === "1s" &&
                (!series?.bars.length ||
                  p.clock - series.bars[series.bars.length - 1].ts > 5000) && (
                  <small role="status">
                    {series?.bars.length ? ui("秒K 更新延迟") : ui("等待 Binance 秒K")}
                  </small>
                )}
              {p.anchor && (past.error || !series?.bars.length) && (
                <small role="status">
                  {ui(past.error ||
                    (series ? "此时段暂无已保存行情" : "正在读取历史行情"))}
                </small>
              )}
            </>
          ) : tab === "清算热力图" ? (
            <LiquidationHeatmap symbol={p.symbol} digits={digits} anchor={p.anchor} />
          ) : (
            <div className="definition-grid">
              {tab === "衍生数据" &&
                [
                  ["mark-price", "markPx", "标记价格 · USDT"],
                  ["open-interest", "oi", "未平仓量 · " + base(p.symbol) + ""],
                  ["funding-rate", "fundingRate", "资金费率 · 比例"],
                  ["basis", "bp", "标记相对指数基差 · bp"],
                ].map(([name, field, label]) => {
                  const values = (derivs || [])
                    .filter((r) => r.name === name)
                    .map((r) => r.payload[field]);
                  return (
                    <div key={name}>
                      <small>{ui(label)}</small>{" "}
                      <b>
                        {fmt(values.at(-1), name === "funding-rate" ? 6 : name === "mark-price" ? digits : 2)}
                      </b>
                      <Spark values={values} />
                    </div>
                  );
                })}
              {tab !== "衍生数据" &&
                (tab === "技术指标"
                  ? Object.entries(series?.indicators || {}).map(([k, v]) => [
                      k.toUpperCase(),
                      fmt(v),
                    ])
                  : [
                      ["交易所", "Binance"],
                      ["合约代码", p.symbol],
                      ["结算币种", ch.instruments?.settleCcy],
                      [
                        "单位乘数",
                        String(ch.instruments?.ctVal ?? "—") +
                          " " +
                          base(p.symbol),
                      ],
                      ["最小报价单位", ch.instruments?.tickSz],
                      ["数量步长（基础资产）", ch.instruments?.lotSz],
                      ["成交更新时间", labelTime(tick?.ts) + " 北京时间"],
                    ]
                ).map(([k, v]) => (
                  <div key={k}>
                    <small>
                      <Help
                        term={String(k).toLowerCase()}
                        context={
                          ctx +
                          p.frame +
                          " · " +
                          labelTime(
                            p.anchor
                              ? series?.indicator_asof
                              : series?.bars.at(-1)?.ts,
                          ) +
                          " 北京时间"
                        }
                      >
                        {k}
                      </Help>
                    </small>
                    <b>{v ?? "—"}</b>
                  </div>
                ))}
            </div>
          )}
        </section>
        <OrderBook fast={p.fastBook?.symbol===p.symbol ? p.fastBook : null} tape={p.tape}
          showQuality={()=>{
            setLower("数据质量");
            requestAnimationFrame(()=>accountPanel.current?.scrollIntoView({block:"nearest"}));
          }} synced={p.timings?.rtt!=null}
          pick={p.side && ordering && !p.anchor ? (px,ts)=>pickPrice.current?.(px,ts) : undefined}
          clock={p.clock} error={error} d={d} quote={tick?.last} digits={digits} />
        {p.side && (
          <aside className="risk-pane">
            <div
              className="desk-resize"
              role="separator"
              tabIndex={0}
              aria-label={ui("风险侧栏宽度")}
              aria-orientation="vertical"
              aria-valuenow={p.width}
              onKeyDown={(e) => {
                if (["ArrowLeft", "ArrowRight"].includes(e.key))
                  p.resize(
                    Math.max(
                      210,
                      Math.min(
                        440,
                        p.width + (e.key === "ArrowLeft" ? 12 : -12),
                      ),
                    ),
                  );
              }}
              onPointerDown={(e) => {
                const el = e.currentTarget,
                  start = e.clientX;
                el.setPointerCapture(e.pointerId);
                const move = (ev: PointerEvent) =>
                  p.resize(
                    Math.max(210, Math.min(440, p.width + start - ev.clientX)),
                  );
                el.addEventListener("pointermove", move);
                el.addEventListener(
                  "lostpointercapture",
                  () => el.removeEventListener("pointermove", move),
                  { once: true },
                );
              }}
            />
            {!p.anchor && <div className="ticket-tabs">
              <button aria-pressed={!ordering} onClick={()=>setOrdering(false)}>{ui("仓位测算")}</button>
              <button aria-pressed={ordering} onClick={showOrder}>{ui("下单")}</button>
            </div>}
            {ordering && !p.anchor ? <OrderTicket pickPrice={pickPrice} draftInput={p.ticket} consumed={p.consumed} key={p.symbol} symbol={p.symbol} protection={protection} onProtection={setProtection}
              clock={p.clock} price={tick?.last == null ? null : Number(tick.last)}
              connected={!!tick && p.clock-tick.ts>=-1000 && p.clock-tick.ts<30000 && !["连接中断","行情读取失败"].includes(p.quality)}/> :
              <Sizing key={p.symbol} item={item} />}
            <button className="utility" onClick={() => p.go("risk")}>
              {ui("打开仓位与纪律")} <ArrowUpRight size={15} />
            </button>
          </aside>
        )}
      </div>
      <section className="below-contract" ref={accountPanel}>
        <div className="desk-tabs">
          {lowerTabs.map((v) => (
            <button
              aria-pressed={lower === v}
              className={lower === v ? "active" : ""}
              onClick={() => setLower(v)}
              key={v}
            >
              {v === "我的持仓" ? (snapshot?.account ? ui("当前仓位 (") + snapshot.account.positions.length + ")" : ui("当前仓位")) : ui(v)}
            </button>
          ))}
        </div>
        {lower === "信号" ? (
          p.alerts
            .filter((a) => a.symbol === p.symbol)
            .slice(0, 5)
            .map((a) => (
              <div className="record" key={a.id}>
                <time>{labelTime(a.at)} {ui("北京时间")}</time>
                {ui(a.detail)}
                <details>
                  <summary>
                    {(
                      {
                        watching: "观察中",
                        confirmed: "已确认",
                        expired: "已过期",
                        invalidated: "已失效",
                        acknowledged: "已读",
                      } as Record<string, string>
                    )[a.lifecycle] || a.lifecycle}
                  </summary>
                  <small>
                    {ui(a.severity)} · {ui(a.rule)}　{ui("失效价")} {fmt(a.invalidation_price, digits)}
                    　{ui("有效至")} {labelTime(a.expires_at)} {ui("北京时间")}
                  </small>
                  <small>
                    {ui("本地预览")}　
                    {(
                      {
                        previewed: "已生成",
                        queued: "排队中",
                        failed: "失败",
                        expired: "过期",
                        grouped: "已归并",
                        cooldown: "冷却中",
                      } as Record<string, string>
                    )[a.delivery_state] || a.delivery_state}
                    　{ui("冷却")} {a.cooldown_seconds}{ui("s · 归并窗")} {a.aggregation_window}
                    s
                    {a.grouped_count
                      ? ui(" · 已合并 ") + a.grouped_count + ui(" 条")
                      : ""}
                  </small>
                  {a.telegram_state && (
                    <small>
                      Telegram　{ui(a.telegram_state)}
                      {a.telegram_message_id
                        ? ui(" · #" + a.telegram_message_id)
                        : ""}
                    </small>
                  )}
                  {!!a.related_event_ids?.length && (
                    <small>{ui("关联事件")}　{ui(a.related_event_ids.join("、"))}</small>
                  )}
                  {a.transitions?.map((t) => (
                    <small key={t.state}>
                      {labelTime(t.at)}　{t.reason}　
                    </small>
                  ))}
                </details>
                {a.lifecycle !== "acknowledged" && (
                  <button onClick={() => ack(a.id)}>{ui("标记已读")}</button>
                )}
              </div>
            ))
        ) : lower === "我的持仓" || lower === "账户余额" ? (
          <PersonalAccount key={lower} symbol={p.symbol} balances={lower === "账户余额"}
            view={snapshot} error={account.error} select={p.select}/>
        ) : lower === "相关消息" ? (
          <>
            {related.error && <p role="alert">{ui(related.error)}</p>}
            {related.value?.items.map((item) => (
              <div className="record" key={item.source + "/" + item.id}>
                <time>{beijingDateTime(item.published)} {ui("北京时间")}</time>
                <small>{item.author || item.source} · {item.source} · {item.ai ? (item.source==="X"?"跟踪价值 ":"AI 重要度 ")+item.ai.score+"/5" : item.ai_pending?ui("待研判"):ui("未评级")}</small>
                <a href={"/events/?story="+encodeURIComponent(item.source+"/"+item.id)}>
                  {item.ai?.summary || item.title} ↗
                </a>
                <small>{item.source==="X"?ui(postBasis(item,p.symbol)):item.ai?.links?.[p.symbol]}</small>
                {item.source!=="X" && item.ai?.impacts?.[p.symbol] && (
                  <small>{ui("AI 初判 ·")} {ui(item.ai.impacts[p.symbol].direction)}　{item.ai.impacts[p.symbol].reason}</small>
                )}
              </div>
            ))}
            {!related.error && !related.value?.items.length && (
              <p className="empty">{related.value ? ui("暂无关联此合约的消息") : ui("正在读取相关消息")}</p>
            )}
          </>
        ) : lower === "合约切换" ? (
          p.instruments.map((i) => (
            <button key={i.symbol} onClick={() => p.select(i.symbol)}>
              {i.symbol}　{fmt(i.channels.tickers?.last, priceDigits(i))}
            </button>
          ))
        ) : (
          <section className="quote-timing">
            <header><strong>Binance · {ui(p.quality)}</strong>
              <span>{p.timings?.rtt != null ? ui("距今包含估算单程耗时") : ui("尚未校时，距今不含终端网络耗时")}{ui("。无成交时最近成交时间可能不变。")}</span>
              <button onClick={() => p.go("status")}>{ui("查看频道历史 ↗")}</button>
            </header>
            {p.timings && <DepthTiming report={p.timings}/>}
            <table><thead><tr><th>{ui("数据")}</th><th>{ui("来源时间 · 北京")}</th><th>{ui("到达服务器用时")}</th><th>{ui("距今")}</th></tr></thead>
              <tbody>{[
                {name:"最新报价",ts:tick?.ts,received:tick?.received},
                {name:"高速 5 档",ts:p.fastBook?.book.ts,received:p.fastBook?.received},
                {name:"12 档快照",ts:d?.book.ts,received:d?.received},
                {name:"标记价格",ts:ch["mark-price"]?.ts,received:ch["mark-price"]?.received},
                {name:"指数价格",ts:d?.idx.ts,received:d?.received},
                {name:"资金费率",ts:fund?.ts,received:fund?.received},
                {name:"持仓量",ts:ch["open-interest"]?.ts,received:ch["open-interest"]?.received}
              ].map(row=><tr key={row.name}><th>{ui(row.name)}</th><td>{bookTime(row.ts)}</td>
                <td>{ui(age(row.received || 0,row.ts))}</td><td>{ui(age(p.clock,row.ts))}</td></tr>)}</tbody>
            </table>
            {error && <span>{ui(error)}</span>}
          </section>
        )}
        {lower === "信号" && !p.alerts.some((a) => a.symbol === p.symbol) && (
          <div className="empty">{ui("该合约暂无已触发信号")}</div>
        )}
        {feedback && <p role="status">{ui(feedback)}</p>}
      </section>
    </div>
  );
}
