"use client";
import { ui } from "./language";
import { createContext, useContext, useEffect, useState } from "react";
import {
  ArrowUpRight,
  ChartCandlestick,
  ChevronDown,
  RefreshCw,
  Radio,
  Search,
} from "lucide-react";
import { instrumentName, matchesContract, symbols } from "./instruments";
import { base, delta, fmt, pct, priceDigits, type Market } from "./types";
import { useFeed } from "./data";
import { ContractIcon } from "./contract-icon";
import { Spark } from "./markets";
import { beijingDateTime, labelTime, wireDuration } from "./time";
import MoveChart from "./move-chart";
import MoveSummary from "./move-summary";
import {
  byCandle,
  channels,
  chartTime,
  type Entry,
  type Kind,
} from "./move-buckets";
import "./market-moves.css";

export const MoveMarket = createContext<Market | null>(null);
type Desk = {
  at: number;
  items: Entry[];
  counts: Partial<Record<Kind, number>>;
  contracts: Record<string, { count: number; last: number }>;
  general: number;
  selected: string | null;
  sources: {
    key: string;
    label: string;
    success: number | null;
    error: string | null;
  }[];
};
type Props = {
  demo: boolean;
  clock: number;
  open: (id: string) => void;
  jump: (s: string, t: number) => void;
};
function Sources({ data }: { data: Desk }) {
  const running = data.sources.filter((s) => !s.error).length;
  return (
    <details
      className="mv-status"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget))
          e.currentTarget.open = false;
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") e.currentTarget.open = false;
      }}
    >
      <summary className={running < data.sources.length ? "mv-warn" : ""}>
        <Radio size={15} /> {ui("数据源")} {running}/{data.sources.length}
        <ChevronDown size={14} />
      </summary>
      <div tabIndex={-1}>
        <b>{ui("最近通信 · 北京时间")}</b>
        {data.sources.map((s) => (
          <span key={s.key} className={s.error ? "mv-warn" : ""}>
            {ui(s.label)}
            <small>{ui(s.error || labelTime(s.success))}</small>
          </span>
        ))}
        <p>
          {ui("量能对比前 30 分钟，放大至少 4 倍。持仓看 5 分钟变化，至少 1.2%。两者另设金额门槛。")}
        </p>
        <p>
          {ui("强平按交易所和方向汇总最近 60 秒，推送可能不全。巨鲸为 Hyperliquid 单笔 25 万美元以上的公开成交。跨所价格可能不同。")}
        </p>
        <p>{ui("只有两家交易所公告、Tree 和方程式快报参与 AI 评级。")}</p>
      </div>
    </details>
  );
}
export default function MarketMoves({ clock, demo, open, jump }: Props) {
  const quotes = useContext(MoveMarket)?.instruments || [];
  const [kind, choose] = useState<Kind>("all");
  const [symbol, filter] = useState("");
  const [general, view] = useState(false);
  const [hours, period] = useState(1);
  const [periodFocus, setFocus] = useState<number | null>(null);
  const [revision, reload] = useState(0);
  const [pin, pick] = useState("");
  const [query, search] = useState("");
  const [previous, cache] = useState<Desk | null>(null);
  const params = new URLSearchParams({
    category: kind,
    hours: String(hours),
    scope: general ? "general" : "chart",
  });
  if (!general && symbol) params.set("symbol", symbol);
  if (demo) params.set("demo", "true");
  if (revision) params.set("_refresh", String(revision));
  const { value: data, error } = useFeed<Desk>(
    "intelligence/moves?" + params,
    6000,
  );
  useEffect(() => {
    if (data) {
      cache(data);
      if (!symbol && data.selected) filter(data.selected);
    }
  }, [data, symbol]);
  const meta = data || previous;
  const stale = !!meta && clock - meta.at > 30000;
  const refresh = () => reload((i) => i + 1);
  // Recover a stalled timer after desktop sleep. Keep the regular feed's
  // backoff on network errors and avoid retry loops on stale server data.
  useEffect(() => {
    if (stale && !document.hidden && !error) refresh();
  }, [stale]);
  const selected = symbol || data?.selected || "";
  const quote = quotes.find((i) => i.symbol === selected);
  const digits = priceDigits(quote);
  const items = data?.items || [];
  const index = Math.max(
    0,
    items.findIndex((e) => e.id === pin),
  );
  const item = items[index];
  const minutes = hours === 1 ? 1 : hours === 6 ? 5 : 15;
  const step = minutes * 60000;
  const { bins, peak } = byCandle(items, step);
  const focus =
    periodFocus !== null && bins.has(periodFocus) ? periodFocus : null;
  const rows = focus === null ? items : bins.get(focus)!;
  const selectedRow = rows.find((e) => e.id === pin);
  const focusOn = (ts: number | null) => {
    setFocus(ts);
    pick("");
  };
  const news = item && (item.kind === "notice" || item.kind === "wire");
  const count = (k: Kind) =>
    k === "all"
      ? Object.values(data?.counts || {}).reduce((n, v) => n + v, 0)
      : data?.counts[k] || 0;
  const contracts = meta?.contracts;
  const sorted = symbols
    .filter((s) => matchesContract(s, query))
    .sort((a, b) =>
      contracts
        ? contracts[b].count - contracts[a].count ||
          contracts[b].last - contracts[a].last
        : 0,
    );
  const switchView = (isGeneral: boolean) => {
    view(isGeneral);
    choose("all");
    focusOn(null);
  };
  const tabs = (Object.keys(channels) as Kind[]).filter(
    (k) => !general || k === "all" || k === "notice" || k === "wire",
  );
  const filters = (
    <div className="mv-types" role="group" aria-label={ui("异动类型")}>
      {tabs.map((k) => (
        <button
          key={k}
          data-kind={k}
          aria-pressed={kind === k}
          onClick={() => {
            choose(k);
            focusOn(null);
          }}
        >
          {k !== "all" && <i />}
          {ui(channels[k])} <b>{data ? count(k) : "—"}</b>
        </button>
      ))}
      {count(kind) > items.length && (
        <small>{ui("仅显示最近")} {items.length} {ui("条")}</small>
      )}
    </div>
  );
  const detail = item ? (
    <article className="mv-detail" key={item.id} data-kind={item.kind}>
      <div className="mv-line">
        <b>
          <i />
          {ui(channels[item.kind])}
        </b>
        <span>{item.author}</span>
        <time>{beijingDateTime(item.published, true)}</time>
        {news && (
          <strong>
            {item.score ? ui("重要度 ") + item.score + "/5" : ui("等待评级")}
          </strong>
        )}
      </div>
      <h3>{item.title}</h3>
      {item.detail && <p>{ui(item.detail)}</p>}
      {news && item.reason && <p>{item.reason}</p>}
      <div className="mv-actions">
        {news && (
          <button onClick={() => open("News/" + item.id)}>
            {ui("事件详情")} <ArrowUpRight size={15} />
          </button>
        )}
        {item.url?.startsWith("https://") && (
          <a href={item.url} rel="noreferrer" target="_blank">
            {ui("原文 ↗")}
          </a>
        )}
        <small>{ui("发布至收录")} {ui(wireDuration(item.received - item.published))}</small>
      </div>
    </article>
  ) : (
    <div className="mv-empty">
      {error
        ? ui("异动读取失败，正在重试")
        : !data
          ? ui("正在读取异动")
          : general
            ? ui("暂无未关联合约的快报或公告")
            : ui("当前合约在所选时段没有匹配的异动")}
    </div>
  );
  return (
    <section className="moves" aria-label={ui("市场异动看板")}>
      <div className="mv-controls">
        <button aria-pressed={!general} onClick={() => switchView(false)}>
          <ChartCandlestick size={16} />
          {ui("合约看板")}
        </button>
        <button aria-pressed={general} onClick={() => switchView(true)}>
          {ui("综合快报")} <b>{meta?.general ?? "—"}</b>
        </button>
        <span className="mv-gap" />
        {error || stale ? (
          <strong role="alert">
            {error ? ui("异动刷新失败") : ui("数据延迟")}
            {meta && ui(" · 上次 ") + labelTime(meta.at)}
          </strong>
        ) : (
          meta && <small>{labelTime(meta.at)} {ui("更新")}</small>
        )}
        <button
          className="mv-refresh"
          aria-label={ui("刷新异动及行情")}
          title={ui("刷新异动及行情")}
          onClick={refresh}
        >
          <RefreshCw size={14} />
        </button>
        {meta && !stale && !error && <Sources data={meta} />}
        <div className="mv-period" aria-label={ui("异动时段")} role="group">
          {[1, 6, 24].map((h) => (
            <button
              key={h}
              aria-pressed={hours === h}
              onClick={() => {
                period(h);
                focusOn(null);
              }}
            >
              {h} {ui("小时")}
            </button>
          ))}
        </div>
      </div>
      {general ? (
        <div className="mv-general">
          <div className="mv-index">
            <h3>{ui("尚未关联合约的快报与公告")}</h3>
            {filters}
            {items.map((e) => (
              <button
                key={e.id}
                className="mv-brief"
                aria-pressed={e === item}
                onClick={() => pick(e.id)}
              >
                <small>
                  {labelTime(e.published)}　{e.author}
                </small>
                {e.title}
              </button>
            ))}
          </div>
          {detail}
        </div>
      ) : (
        <div className="mv-body">
          <aside className="mv-list">
            <label>
              <Search size={15} />
              <input
                aria-label={ui("搜索异动合约")}
                placeholder={ui("搜索合约")}
                value={query}
                type="search"
                onChange={(e) => search(e.target.value)}
              />
            </label>
            <div className="mv-cols">
              <span>{ui("合约")}</span>
              <span>{ui("24h 涨跌")}</span>
              <span>{ui("异动数")}</span>
            </div>
            <div className="mv-assets">
              {sorted.map((s) => {
                const q = quotes.find((i) => i.symbol === s),
                  change = delta(q),
                  n = contracts?.[s]?.count;
                return (
                  <button
                    key={s}
                    className="mv-asset"
                    aria-pressed={selected === s}
                    onClick={() => {
                      filter(s);
                      focusOn(null);
                    }}
                    title={ui(instrumentName(s))}
                  >
                    <span>
                      <ContractIcon symbol={s} />
                      {base(s)}
                    </span>
                    <span
                      style={{
                        color:
                          change == null
                            ? "var(--quiet)"
                            : change >= 0
                              ? "var(--up)"
                              : "var(--down)",
                      }}
                    >
                      {!!q?.trail.length && (
                        <Spark values={q.trail} height={21} />
                      )}
                      {pct(change)}
                    </span>
                    <b className={n ? "mv-count" : ""}>{n ?? "—"}</b>
                  </button>
                );
              })}
              {!sorted.length && <div className="mv-empty">{ui("没有匹配的合约")}</div>}
            </div>
          </aside>
          <div className="mv-main">
            <div className="mv-title">
              {selected && (
                <>
                  <ContractIcon symbol={selected} />
                  <h2>
                    {base(selected)}
                    <span> / USDT</span>
                  </h2>
                  <small>{ui("Binance 永续")}</small>
                  <small>{ui("最新价")}</small>
                  <strong>{fmt(quote?.channels.tickers?.last, digits)}</strong>
                  <button
                    onClick={() =>
                      jump(
                        selected,
                        selectedRow
                          ? chartTime(selectedRow)
                          : (focus ?? (item ? chartTime(item) : meta!.at)),
                      )
                    }
                  >
                    {ui("合约终端")} <ArrowUpRight size={16} />
                  </button>
                </>
              )}
            </div>
            {filters}
            <div className="mv-analysis">
              {selected && meta && (
                <MoveChart
                  key={selected + hours}
                  symbol={selected}
                  hours={hours}
                  minutes={minutes}
                  revision={revision}
                  digits={digits}
                  at={meta.at}
                  bins={bins}
                  peak={peak}
                  focus={focus}
                  selected={selectedRow}
                  focusOn={focusOn}
                />
              )}
              {rows.length > 0 ? (
                <MoveSummary
                  key={[selected, hours, kind, focus].join("/")}
                  symbol={selected}
                  rows={rows}
                  hours={hours}
                  partial={
                    items.filter((e) => e.kind === "whale").length <
                      count("whale") &&
                    (kind === "all" || kind === "whale")
                  }
                  step={step}
                  focus={focus}
                  reset={() => focusOn(null)}
                  selected={selectedRow}
                  select={(e) => pick(e?.id || "")}
                  jump={jump}
                  open={open}
                />
              ) : (
                <div className="mv-empty">
                  {error
                    ? ui("正在重试")
                    : !data
                      ? ui("正在读取异动")
                      : ui("该时段暂无匹配的异动")}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
