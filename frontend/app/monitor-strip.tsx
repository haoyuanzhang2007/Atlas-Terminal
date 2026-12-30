"use client";
import { ui } from "./language";
import { beijingDateTime } from "./time";
import { useState } from "react";
import { Chart } from "./chart";
import { defaultStudy } from "./chart-options";
import type { AccountView } from "./personal-account";
import { useFeed } from "./data";
import { primarySymbol, secondarySymbol, symbols } from "./instruments";
import {
  fmt,
  base,
  priceDigits,
  states,
  type AlertItem,
  type EventItem,
  type Instrument,
  type Series,
  type Status,
} from "./types";

function CompareChart({
  link,
  symbol,
  frame,
  digits,
  light,
  open,
}: {
  symbol: string;
  frame: string;
  digits: number;
  light: boolean;
  link: EventTarget;
  open: (s: string) => void;
}) {
  const { value, error } = useFeed<Series>(
    "market/candles?instrument_id=binance:" + symbol + "&timeframe=" + frame,
    frame === "1s" ? 1000 : 10000,
  );
  return (
    <section>
      <button onClick={() => open(symbol)}>
        {base(symbol)} {ui("/ USDT · 永续 ↗")}
      </button>
      {error && <small>{ui(error)}</small>}
      <Chart
        link={link}
        bars={value?.bars || []}
        light={light}
        line={false}
        symbol={symbol}
        frame={frame}
        digits={digits}
        averages
        study={defaultStudy}
        studies={null}
      />
    </section>
  );
}
export default function MonitorStrip({
  status,
  instruments,
  frame,
  light,
  events,
  alerts,
  jump,
  openEvent,
  open,
  go,
}: {
  status: Status | null;
  instruments: Instrument[];
  frame: string;
  light: boolean;
  events: EventItem[];
  alerts: AlertItem[];
  jump: (s: string, t: number) => void;
  openEvent: (e: EventItem) => void;
  open: (s: string) => void;
  go: (p: string) => void;
}) {
  const [link] = useState(() => new EventTarget());
  const [charts, setCharts] = useState(false),
    [period, setPeriod] = useState(frame);
  const [first, setFirst] = useState(primarySymbol),
    [second, setSecond] = useState(secondarySymbol);
  const { value: view, error: accountError } = useFeed<AccountView>("personal/account", 10000);
  const account = !accountError && (view?.state === "live" || view?.state === "rest") ? view.account : null;
  const event = events
    .filter((e) => e.source === "Official")
    .sort((a, b) => b.published - a.published)[0];
  const alert = alerts[0];
  return (
    <section className="monitor-strip">
      <div className="monitor-quotes">
        <h2>{ui("市场监控")}</h2>
        <button aria-expanded={charts} onClick={() => setCharts(!charts)}>
          {charts ? ui("收起双图") : ui("双图对照")}
        </button>
      </div>
      {charts && (
        <>
          <div className="trade-toolbar">
            {["1s", "1m", "5m", "15m", "1h", "4h", "1d"].map((f) => (
              <button
                key={f}
                className={period === f ? "on" : ""}
                onClick={() => setPeriod(f)}
              >
                {ui(f)}
              </button>
            ))}
            {[
              { label: "对照合约 A", value: first, exclude: second, select: setFirst },
              { label: "对照合约 B", value: second, exclude: first, select: setSecond },
            ].map(({ label, value, exclude, select }) => (
              <select
                key={label}
                aria-label={ui(label)}
                value={value}
                onChange={(e) => select(e.target.value)}
              >
                {symbols
                  .filter((s) => s !== exclude)
                  .map((s) => (
                    <option key={s} value={s}>
                      {base(s)}
                    </option>
                  ))}
              </select>
            ))}
          </div>
          <div className="compare-charts">
            {[first, second].map((s) => (
              <CompareChart
                link={link}
                key={s}
                symbol={s}
                digits={priceDigits(instruments.find((i) => i.symbol === s))}
                frame={period}
                light={light}
                open={open}
              />
            ))}
          </div>
        </>
      )}
      <div className="monitor-brief">
        <button onClick={() => (event ? openEvent(event) : go("events"))}>
          <small>
            {ui("最新官方公告")}　
            {event && beijingDateTime(event.published) + ui(" 北京时间")}
          </small>
          <span>{event?.title || ui("暂无官方公告")}</span>
        </button>
        <button
          onClick={() => (alert ? jump(alert.symbol, alert.at) : go("chart"))}
        >
          <small>
            {ui("最近信号")}　
            {alert &&
              base(alert.symbol) +
                " · " +
                beijingDateTime(alert.at) +
                ui(" 北京时间")}
          </small>
          <span>{ui(alert?.detail || "暂无信号")}</span>
        </button>
        <button onClick={() => go("risk")}>
          <small>{ui("仓位与纪律 · 只读账户")}</small>
          <span>{account ? (ui("永续持仓 ") + (account.positions.length) + ui(" 笔　查看资金与收益 ↗")) : ui("查看账户状态与开仓规则 ↗")}</span>
        </button>
        <button onClick={() => go("status")}>
          <small>{ui("数据与服务")}</small>
          <span>
            {ui(states[status?.state || "unknown"])}　{ui("队列")} {fmt(status?.backlog, 0)}
          </span>
        </button>
      </div>
    </section>
  );
}
