"use client";
import { ui, language } from "./language";
import { useState } from "react";
import { ArrowUpRight, ChevronDown, ChevronRight, Undo2 } from "lucide-react";
import {
  byAction,
  channels,
  chartTime,
  whaleBalance,
  type Entry,
} from "./move-buckets";
import { beijingDateTime, labelTime } from "./time";
import { fmt } from "./types";

function money(n: number) {
  if (language() === "en") return Intl.NumberFormat("en", {notation:"compact", maximumFractionDigits:2}).format(n);
  return n >= 10000 ? fmt(n / 10000, 2) + " 万" : fmt(n, 0);
}

function WhaleSummary({
  balance,
  show,
}: {
  balance: NonNullable<ReturnType<typeof whaleBalance>>;
  show: (name: string) => void;
}) {
  const { buy, sell, buyPercent, verdict, count, total, delta } = balance;
  const tone =
    verdict === "偏多" ? "buy" : verdict === "偏空" ? "sell" : "neutral";
  return (
    <section className="mv-whales" aria-label={ui("巨鲸成交倾向")}>
      <div className="mv-bias">
        <b>{ui("巨鲸成交")}</b>
        <small>{count === total ? total : ui(count + "/" + total)} {ui("条")}</small>
        <strong data-side={tone}>{ui(verdict)}</strong>
      </div>
      {buyPercent !== null && (
        <>
          <div className="mv-shares">
            <b data-side="buy">{ui("买入")} {fmt(buyPercent, 1)}%</b>
            <b data-side="sell">{ui("卖出")} {fmt(100 - buyPercent, 1)}%</b>
          </div>
          <div className="mv-ratio" aria-hidden="true">
            <i style={{ width: buyPercent + "%" }} />
          </div>
          <div className="mv-totals">
            <span>{money(buy.amount)} {ui("美元")}</span>
            <span>{money(sell.amount)} {ui("美元")}</span>
          </div>
          <div className="mv-diff">
            {delta === 0
              ? ui("买卖金额相同")
              : ui(delta > 0 ? "买入比卖出多 " : "卖出比买入多 ") +
                money(Math.abs(delta)) +
                ui(" 美元")}
          </div>
          <div className="mv-legs">
            {[buy, sell].map((side, i) => (
              <div key={i} data-side={i === 0 ? "buy" : "sell"}>
                <div className="mv-leg-head">
                  <span>
                    {i === 0 ? ui("买入") : ui("卖出")} · {side.count} {ui("条")}
                  </span>
                  <span>{ui("万美元")}</span>
                </div>
                {side.actions.map((a) => (
                  <button
                    key={a.name}
                    disabled={!a.count}
                    title={
                      ui(a.name +
                      " " +
                      a.count) +
                      ui(" 条，合计约 ") +
                      fmt(a.amount, 0) +
                      ui(" 美元")
                    }
                    aria-label={
                      ui(a.name +
                      " " +
                      a.count) +
                      ui(" 条，合计约 ") +
                      fmt(a.amount, 0) +
                      ui(" 美元")
                    }
                    onClick={() => show(a.name)}
                  >
                    <span>
                      {ui(a.name)} <small>{a.count}</small>
                    </span>
                    <b>{a.count ? fmt(a.amount / 10000, 2) : "—"}</b>
                  </button>
                ))}
              </div>
            ))}
          </div>
        </>
      )}
      <details className="mv-method">
        <summary>{ui("如何判断多空倾向")}</summary>
        <p>
          {ui("按 Hyperliquid 已核对的地址成交金额计算。买入包括开多、加多、减空、平空、空翻多，卖出包括反向动作。翻仓按整笔金额计一次。")}
        </p>
        <p>
          {ui("买入占比达到 55% 显示偏多，卖出达到 55% 显示偏空，其余为多空均衡。少于 3 条、记录不全或超过显示上限时，暂不判断。")}
        </p>
        <p>
          {ui("仅统计已显示且能识别的巨鲸记录，同笔交易可能包含买卖双方。成交倾向不能代表全市场仓位或预测价格。")}
        </p>
      </details>
    </section>
  );
}

type Props = {
  hours: number;
  partial: boolean;
  rows: Entry[];
  focus: number | null;
  step: number;
  symbol: string;
  select: (entry: Entry | null) => void;
  selected?: Entry;
  reset: () => void;
  open: (id: string) => void;
  jump: (s: string, t: number) => void;
};
export default function MoveSummary({
  hours,
  partial,
  rows,
  focus,
  step,
  symbol,
  select,
  selected,
  reset,
  open,
  jump,
}: Props) {
  const groups = byAction(rows);
  const balance = whaleBalance(groups, partial);
  const other = groups.filter(
    (g) =>
      g.kind !== "whale" ||
      !g.unit ||
      !Number.isSafeInteger(g.sum) ||
      g.sum <= 0,
  );
  const [expanded, expand] = useState("");
  const [bySize, sort] = useState(false);
  const active = groups.find((g) => g.name === expanded);
  function show(name: string) {
    const g = groups.find((group) => group.name === name);
    if (!g) return;
    expand(name);
    select(g.rows.length === 1 ? g.rows[0].item : null);
    sort(false);
  }
  const list = active?.rows ?? [];
  const instances =
    bySize && active?.unit
      ? [...list].sort((a, b) => b.amount! - a.amount!)
      : list;
  const span =
    focus === null
      ? ui("近 ") + hours + ui(" 小时")
      : beijingDateTime(focus).slice(5) +
        " – " +
        labelTime(focus + step).slice(0, 5);
  return (
    <aside className="mv-summary" aria-label={ui("异动汇总")}>
      <div className="mv-summary-head">
        <h3>
          {ui("异动汇总")} <span>{rows.length} {ui("条")}</span>
        </h3>
        {focus !== null && (
          <button onClick={reset}>
            <Undo2 size={14} />
            {ui("全时段")}
          </button>
        )}
      </div>
      <div className="mv-scope">{ui(span)} {ui("· 北京时间")}</div>
      <div className="mv-summary-scroll" key={active?.name || "summary"}>
        {!active ? (
          <>
            {balance && <WhaleSummary balance={balance} show={show} />}
            {other.map((g) => {
              const largest = g.rows.reduce(
                (n, r) => Math.max(n, r.amount || 0),
                0,
              );
              return (
                <button
                  key={g.name}
                  className="mv-group"
                  data-kind={g.kind}
                  onClick={() => show(g.name)}
                >
                  <span className="mv-group-title">
                    <i />
                    {ui(g.name)}

                    <b>{g.rows.length} {ui("条")}</b>
                    <ChevronRight size={15} />
                  </span>
                  {g.unit ? (
                    <>
                      <span className="mv-amount">
                        {money(g.sum)} <small>{ui(g.unit)}</small>
                        {g.rows.length > 1 && (
                          <small>{ui("最大")} {money(largest)}</small>
                        )}
                      </span>
                      <span className="mv-meter">
                        <i
                          style={{
                            width: (g.rows.length / rows.length) * 100 + "%",
                          }}
                        />
                      </span>
                    </>
                  ) : (
                    <span className="mv-preview">{g.rows[0].item.title}</span>
                  )}
                </button>
              );
            })}
          </>
        ) : (
          <>
            <div className="mv-back">
              <button
                onClick={() => {
                  expand("");
                  select(null);
                }}
              >
                {ui("‹ 返回汇总")}
              </button>
              {active.unit && (
                <select
                  aria-label={ui("明细排序")}
                  value={bySize ? "amount" : "time"}
                  onChange={(e) => sort(e.target.value === "amount")}
                >
                  <option value="time">{ui("时间优先")}</option>
                  <option value="amount">{ui("金额优先")}</option>
                </select>
              )}
            </div>
            <h4>
              {ui(active.name)} · {list.length} {ui("条")}{" "}
              {active.unit && ui(" · " + money(active.sum) + " " + active.unit)}
            </h4>
            {instances.map(({ item, amount, who }) => {
              const isOpen = selected?.id === item.id,
                news = item.kind === "wire" || item.kind === "notice";
              return (
                <div className="mv-record" key={item.id}>
                  <button
                    aria-expanded={isOpen}
                    onClick={() => select(isOpen ? null : item)}
                  >
                    <time>{labelTime(item.published)}</time>
                    {amount !== null ? (
                      <>
                        <span>{ui(who)}</span>
                        <b>{fmt(amount, 0)}</b>
                      </>
                    ) : (
                      <span>{item.title}</span>
                    )}
                    <ChevronDown size={14} />
                  </button>
                  {isOpen && (
                    <div className="mv-evidence">
                      <small>
                        {item.author} · {ui(channels[item.kind])}{" "}
                        {news &&
                          (item.score
                            ? " · " + item.score + "/5"
                            : " · 等待评级")}
                      </small>
                      {item.detail && <p>{ui(item.detail)}</p>}
                      {news && item.reason && <p>{item.reason}</p>}
                      <div>
                        <button onClick={() => jump(symbol, chartTime(item))}>
                          {ui("定位 K 线")} <ArrowUpRight size={13} />
                        </button>
                        {news && (
                          <button onClick={() => open("News/" + item.id)}>
                            {ui("事件详情")}
                          </button>
                        )}
                        {item.url?.startsWith("https://") && (
                          <a href={item.url} target="_blank" rel="noreferrer">
                            {ui("原文 ↗")}
                          </a>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </>
        )}
      </div>
    </aside>
  );
}
