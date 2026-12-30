"use client";
import { ui } from "./language";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  ArrowUpRight,
  ChevronRight,
  Star,
  ArrowDownUp,
  Activity,
  Landmark,
  Globe2,
  Fuel,
  BarChart3,
} from "lucide-react";
import { type Instrument, fmt, delta, priceDigits } from "./types";
import { type Macro, compact } from "./data";
import { instrumentName, popular, symbols } from "./instruments";
import { ContractIcon } from "./contract-icon";
import { loadContracts, rememberFavorites, savedFavorites, syncFavorites } from "./favorite-sync";

export function Spark({
  values,
  cls = "",
  height = 32,
}: {
  values: number[];
  cls?: string;
  height?: number;
}) {
  if (values.length < 2) return <span className="muted">—</span>;
  const lo = Math.min(...values),
    hi = Math.max(...values);
  const path = values
    .map((n, i) =>
      [
        (i * 140) / (values.length - 1),
        height - 3 - ((n - lo) / (hi - lo || 1)) * (height - 6),
      ].join(","),
    )
    .join(" ");
  return (
    <svg
      viewBox={"0 0 140 " + height}
      aria-label={ui("历史走势")}
      preserveAspectRatio="none"
      className={"spark " + cls}
      style={{ height }}
    >
      <polyline
        points={path}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}
function MacroIcon({ group }: { group: string }) {
  const Icon =
    group === "外汇"
      ? Globe2
      : group === "商品"
        ? Fuel
        : group === "利率"
          ? Landmark
          : group === "数字资产"
            ? Activity
            : BarChart3;
  return (
    <span className="coin">
      <Icon size={17} strokeWidth={2} />
    </span>
  );
}
function signed(v: number | null) {
  return v == null ? "—" : (v >= 0 ? "+" : "") + fmt(v);
}
function macroChange(m: Macro) {
  const a = m.points.at(-1)?.value,
    b = m.points.at(-2)?.value;
  if (a == null || b == null) return null;
  return m.unit === "%" || m.unit === "bp" || m.unit === "分"
    ? a - b
    : b
      ? 100 * (a / b - 1)
      : null;
}
export function changeUnit(m: Macro) {
  if (m.unit === "%") return "百分点";
  if (m.unit === "bp" || m.unit === "分") return m.unit;
  return "%";
}
const reading:Record<string,string>={
  SP500:"美国大盘股走势，反映股票市场整体风险偏好。",VIXCLS:"标普 500 期权隐含的未来 30 天年化波动预期，不预测涨跌方向。",
  FNG:"加密市场情绪，越接近 0 越恐惧，越接近 100 越贪婪。",
  NASDAQCOM:"纳斯达克上市股票的综合表现，对科技股较敏感。",DJIA:"美国 30 家蓝筹公司的价格加权指数。",
  DTWEXBGS:"按贸易权重衡量美元相对主要货币的变化，上行代表美元走强。",
  US2Y:"美国两年期国债收益率，对短期政策利率预期敏感。",US10Y:"美国十年期国债收益率，常用作长期美元贴现率的参考。",
  US30Y:"美国三十年期国债收益率，反映长期通胀与期限溢价预期。",SOFR:"以美国国债为抵押的隔夜美元融资成本。",
  T10Y2Y:"十年减两年期美债收益率。负值表示倒挂，100 基点等于 1 个百分点。",
  CPIYOY:"美国消费者价格较一年前的变动，衡量通胀。",UNRATE:"失业者占美国劳动力的比例。",EFFR:"银行间隔夜无担保美元资金的实际交易利率。",
  DCOILWTICO:"美国西得克萨斯轻质原油现货价格，单位为美元每桶。",DCOILBRENTEU:"布伦特原油现货价，是国际能源成本参考。",
  TOTAL:"全球加密资产流通市值合计。",VOL:"加密市场过去 24 小时成交金额。","BTC.D":"比特币占全球加密资产流通市值的比例。",
  EURUSD:"每欧元可兑换的美元数。",USDJPY:"每美元可兑换的日元数。",USDCNY:"每美元可兑换的人民币数。",GBPUSD:"每英镑可兑换的美元数。",
  CPI:"美国消费价格水平指数，需结合基期理解。",PAYEMS:"美国非农就业总人数，单位为千人。"
};
export function MacroDetail({ m, onClose }: { m: Macro; onClose: () => void }) {
  const p = m.points.at(-1);
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    panel.current?.scrollIntoView({ block: "nearest" });
  }, [m.id]);
  return (
    <section className="macro-detail panel" ref={panel}>
      <div className="panel-title">
        <h2>
          {ui(m.name)} <small>{m.id}</small>
        </h2>
        <button onClick={onClose}>{ui("收起")}</button>
      </div>
      <p className="macro-reading">{ui(reading[m.id])}</p>
      <div className="big-value">
        {fmt(p?.value)} <small>{ui(m.unit)}</small>
      </div>
      <Spark values={m.points.map((p) => p.value)} height={85} />
      <div className="detail-meta">
        {ui("观测期")} {ui(p?.date || "—")}　·　{ui(m.frequency)}{ui("频 · 前期变化")}{" "}
        {ui(signed(macroChange(m)))} {ui(changeUnit(m))}　·　
        <a href={m.url} target="_blank" rel="noreferrer">
          {ui(m.provider)} {ui("原始数据 ↗")}
        </a>
      </div>
      {m.status?.error && <small>{p ? ui("更新失败，显示最近一次观测。") : ui("更新失败，暂无观测。")}</small>}
    </section>
  );
}
export default function Markets({
  instruments,
  monitor,
  macro,
  macroError,
  open,
  focus,
  setFocus,
}: {
  instruments: Instrument[];
  monitor: ReactNode;
  macro: Macro[];
  macroError: string;
  open: (s: string) => void;
  focus: string;
  setFocus: (s: string) => void;
}) {
  const [group, setGroup] = useState("全部"),
    [sort, setSort] = useState<"name" | "change" | null>(null),
    [asc, setAsc] = useState(false);
  const [stars, setStars] = useState<string[]>([]);
  const [syncError, setSyncError] = useState("");
  const [busy, setBusy] = useState(true);
  const writing = useRef(false);
  const [syncRound, setSyncRound] = useState(0);
  function remember(ids: string[], complete = false) {
    setStars(ids);
    rememberFavorites(ids, complete);
  }
  useEffect(() => {
    const request = new AbortController();
    const saved = savedFavorites();
    setStars(saved);
    setSyncError("");
    setBusy(true);
    syncFavorites(saved, request.signal).then((items) => {
      if (request.signal.aborted) return;
      remember(items, true);
      setBusy(false);
    }).catch(() => {
      if (!request.signal.aborted) setSyncError("自选同步失败");
    });
    return () => request.abort();
  }, [syncRound]);
  const by = (id: string) => macro.find((m) => m.id === id),
    detail = by(focus);
  async function star(id: string) {
    if (busy || writing.current) return;
    const enabled = !stars.includes(id);
    if (!symbols.includes(id)) {
      remember(enabled ? [...stars, id] : stars.filter((s) => s !== id));
      return;
    }
    writing.current = true;
    setBusy(true);
    try {
      const res = await fetch("/api/v1/workspace/favorites/" + encodeURIComponent(id), {
        method: "PUT", headers: {"Content-Type":"application/json"},
        body: JSON.stringify({starred: enabled}),
      });
      const contracts = await loadContracts(res);
      remember([...stars.filter((s) => !symbols.includes(s)), ...contracts]);
      setSyncError("");
    } catch { setSyncError("自选更新未确认"); }
    finally { writing.current = false; setBusy(false); }
  }
  function sortBy(k: "name" | "change") {
    setAsc(sort === k ? !asc : k === "name");
    setSort(k);
  }
  const macroRows = macro.map((m) => ({
    id: m.id,
    name: m.name,
    group: m.group,
    value: m.points.at(-1)?.value,
    unit: m.unit,
    digits: m.group === "外汇" ? 4 : 2,
    change: macroChange(m),
    suffix: changeUnit(m),
    trail: m.points.map((p) => p.value),
    period: m.points.at(-1)?.date || "—",
    range:
      m.points.length > 1
        ? [
            Math.min(...m.points.map((p) => p.value)),
            Math.max(...m.points.map((p) => p.value)),
          ]
        : [],
    source: m.provider,
    open: () => setFocus(m.id),
  }));
  const rows = [
    ...instruments.map((i) => ({
      id: i.symbol,
      name: ui(instrumentName(i.symbol)) + " / USDT",
      group: "永续合约",
      value: i.channels.tickers?.last,
      unit: "USDT",
      digits: priceDigits(i),
      change: delta(i),
      suffix: "%",
      trail: i.trail,
      period: "24h",
      range:
        i.channels.tickers?.low24h != null &&
        i.channels.tickers?.high24h != null
          ? [
              Number(i.channels.tickers.low24h),
              Number(i.channels.tickers.high24h),
            ]
          : [],
      source: "Binance",
      open: () => open(i.symbol),
    })),
    ...macroRows,
  ].filter(
    (r) =>
      group === "全部" ||
      (group === "热门" ? popular.includes(r.id) : group === "自选" ? stars.includes(r.id) : r.group === group),
  );
  if (sort)
    rows.sort(
      (a, b) =>
        (asc ? 1 : -1) *
        (sort === "name"
          ? a.name.localeCompare(b.name)
          : (a.change ?? -Infinity) - (b.change ?? -Infinity)),
    );
  return (
    <>
      {macroError && <p role="status">{ui("宏观数据")}{ui(macroError)}</p>}
      <div className="market-lead">
        {[
          ["SP500", "标普 500 指数"],
          ["VIXCLS", "VIX 恐慌指数"],
          ["FNG", "加密恐惧与贪婪指数"],
        ].map(([id, name]) => {
          const m = by(id);
          const latest = m?.points.at(-1);
          const change = m ? macroChange(m) : null;
          return (
            <button
              key={id}
              className="lead-index"
              disabled={!latest}
              onClick={() => setFocus(focus === id ? "" : id)}
              aria-expanded={!!detail && focus === id}
            >
              <span className="lead-identity">
                <strong title={ui(reading[id])}>{ui(m?.name || name)}</strong>
                {latest && <ArrowUpRight size={16} />}
              </span>
              <span className="lead-reading">
                <span>
                  <b>{fmt(latest?.value, id === "FNG" ? 0 : 2)} <small>{id === "FNG" ? "/ 100" : ui("点")}</small></b>
                  {change != null && m && (
                    <span className="lead-change">
                      {signed(change)}{ui(changeUnit(m))} <small>{ui("较前期")}</small>
                    </span>
                  )}
                </span>
                {m && m.points.length > 1 && (
                  <span className="lead-trace">
                    <Spark values={m.points.map((p) => p.value)} height={38} />
                  </span>
                )}
              </span>
              <span className="macro-tip">{ui(reading[id])}</span>
              <span className="lead-facts">
                {m?.provider && <span>{ui(m.provider)}</span>}
                <span>{latest ? <time dateTime={latest.date}>{latest.date}</time> : ui("暂无观测")}</span>
                {m?.status?.error && <span>{ui("更新失败")}</span>}
              </span>
            </button>
          );
        })}
        <section className="rates-sheet">
          <h2>{ui("美元利率")}</h2>
          {[
            ["US2Y", "2 年期美债"],
            ["US10Y", "10 年期美债"],
            ["SOFR", "隔夜融资利率"],
            ["T10Y2Y", "10 年 − 2 年利差"],
          ].map(([id, name]) => {
            const m = by(id);
            return (
              <button key={id} onClick={() => setFocus(id)} disabled={!m}>
                <span>{ui(name)}</span>
                {id === "T10Y2Y" && m && (
                  <Spark
                    values={m.points.slice(-50).map((p) => p.value)}
                    height={15}
                  />
                )}
                <b>
                  {fmt(m?.points.at(-1)?.value, id === "T10Y2Y" ? 0 : 2)}{" "}
                  <small>{id === "T10Y2Y" ? "bp" : "%"}</small>
                </b>
              </button>
            );
          })}
        </section>
      </div>
      <div className="global-tape" aria-label={ui("加密市场")}>
        {[
          ["TOTAL", "全球加密市值", "USD"],
          ["VOL", "24h 成交额", "USD"],
          ["BTC.D", "BTC 市占率", "%"],
        ].map(([id, name, unit]) => {
          const m = by(id),
            value = m?.points.at(-1)?.value;
          return (
            <button key={id} disabled={!m} onClick={() => setFocus(id)}>
              {ui(name)}{" "}
              <strong>{id === "BTC.D" ? fmt(value) : compact(value)}</strong>{" "}
              <small>{ui(unit)}</small>
            </button>
          );
        })}
      </div>
      <div className="world-index">
        {["NASDAQCOM","DJIA","DTWEXBGS","CPIYOY","UNRATE","DCOILWTICO","USDJPY","USDCNY"].map(id=>{
          const m=by(id), last=m?.points.at(-1),change=m?macroChange(m):null;
          if(!m)return null;
          return <button key={id} title={ui(reading[id])} onClick={()=>setFocus(focus===id?"":id)} aria-pressed={focus===id}>
            <span>{ui(m.name)}<small>{ui(last?.date || "暂无观测")}</small></span>
            <b>{fmt(last?.value)} <small>{ui(m.unit)}</small></b>
            <span className={(change??0)>0?"pos":(change??0)<0?"neg":""}>{change==null?"—":ui(signed(change)+changeUnit(m))}</span>
          </button>
        })}
      </div>
      {detail && <MacroDetail m={detail} onClose={() => setFocus("")} />}
      {monitor}
      {syncError && <p role="status">{ui(syncError)}　<button type="button" onClick={() => setSyncRound(n => n + 1)}>{ui("重新同步")}</button></p>}
      <div className="asset-tabs">
        {[
          "全部",
          "热门",
          "自选",
          "永续合约",
          "指数",
          "经济",
          "利率",
          "外汇",
          "商品",
          "数字资产",
        ].map((g) => (
          <button
            aria-pressed={group === g}
            className={group === g ? "active" : ""}
            key={g}
            onClick={() => setGroup(g)}
          >
            {g === "自选" && <Star size={14} />} {ui(g)}
          </button>
        ))}
      </div>
      <div className="asset-table">
        <table>
          <thead>
            <tr>
              <th></th>
              <th
                aria-sort={
                  sort === "name" ? (asc ? "ascending" : "descending") : "none"
                }
              >
                <button onClick={() => sortBy("name")}>
                  {ui("名称")} <ArrowDownUp size={12} />
                </button>
              </th>
              <th>{ui("最新值")}</th>
              <th
                aria-sort={
                  sort === "change"
                    ? asc
                      ? "ascending"
                      : "descending"
                    : "none"
                }
              >
                <button onClick={() => sortBy("change")}>
                  {ui("较前期变化")} <ArrowDownUp size={12} />
                </button>
              </th>
              <th>{ui("走势")}</th>
              <th>{ui("区间位置")}</th>
              <th>{ui("观测期 / 窗口")}</th>
              <th>{ui("来源")}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>
                  <button
                    className={"star " + (stars.includes(r.id) ? "chosen" : "")}
                    disabled={busy}
                    aria-pressed={stars.includes(r.id)}
                    onClick={() => star(r.id)}
                    aria-label={
                      (stars.includes(r.id) ? "移出自选 " : "加入自选 ") +
                      r.name
                    }
                  >
                    <Star size={15} />
                  </button>
                </td>
                <td>
                  <button className="asset-name" onClick={r.open}>
                    {r.group === "永续合约" ? (
                      <ContractIcon symbol={r.id} />
                    ) : (
                      <MacroIcon group={r.group} />
                    )}
                    <strong>
                      {ui(r.name)}
                      <small>
                        {r.group === "永续合约" ? r.id : r.id + " · " + ui(r.group)}
                      </small>
                    </strong>
                  </button>
                </td>
                <td>
                  <b>
                    {r.id === "TOTAL" || r.id === "VOL"
                      ? compact(r.value)
                      : fmt(r.value, r.digits)}
                  </b>
                  <small> {ui(r.unit)}</small>
                </td>
                <td className={(r.change ?? 0) < 0 ? "neg" : "pos"}>
                  {signed(r.change)} <small>{ui(r.suffix)}</small>
                </td>
                <td>
                  <Spark
                    values={r.trail.slice(-45)}
                    cls={
                      (r.trail.at(-1) ?? 0) < (r.trail.at(-45) ?? r.trail[0])
                        ? "neg"
                        : "pos"
                    }
                  />
                </td>
                <td>
                  {r.range.length === 2 && r.range[1] > r.range[0] ? (
                    <span
                      className="range-bar"
                      tabIndex={0}
                      aria-label={r.name + ui(" 区间 ") + r.range.join(ui(" 至 "))}
                      title={
                        (r.group === "永续合约" ? "24 小时" : "图示观测窗口") +
                        "　" +
                        fmt(r.range[0], r.group === "永续合约" ? r.digits : 2) +
                        " – " +
                        fmt(r.range[1], r.group === "永续合约" ? r.digits : 2)
                      }
                    >
                      <i
                        style={{
                          left:
                            Math.max(
                              0,
                              Math.min(
                                100,
                                (100 * (Number(r.value) - r.range[0])) /
                                  (r.range[1] - r.range[0]),
                              ),
                            ) + "%",
                        }}
                      />
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
                <td>{ui(r.period)}</td>
                <td>{r.source}</td>
                <td>
                  <button aria-label={ui("查看 ") + r.name} onClick={r.open}>
                    <ChevronRight size={16} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && (
          <div className="empty">
            {group === "自选" ? ui("点击行情左侧的星标加入自选") : ui("等待数据")}
          </div>
        )}
      </div>
    </>
  );
}
