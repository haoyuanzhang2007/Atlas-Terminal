"use client";

import { ui } from "./language";
import { BellRing, ExternalLink, RefreshCw, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useFeed } from "./data";
import { base, fmt, pct, priceDigits, type Instrument } from "./types";
import { instrumentName, symbols } from "./instruments";
import { beijingDateTime, labelTime } from "./time";
import "./monitoring-center.css";

const delivery = {
  queued: "Telegram 排队中",
  sending: "Telegram 发送中",
  accepted: "Telegram 已接收",
  failed: "Telegram 失败",
  unknown: "Telegram 回执未知",
  armed: "等待触价",
};
const mobileReceipt = { sending: "Bark 发送中", retry: "Bark 等待重试", accepted: "Bark 已接收" };
const intentNames = { either: "双向波动", up: "看涨", down: "看跌" };
type Intent = keyof typeof intentNames;
type Alert = {
  symbol: string;
  id: string;
  direction: "up" | "down";
  target: string;
  created_at: number;
  triggered_at: number | null;
  hit_price: string | null;
  state: keyof typeof delivery;
  bark_state: keyof typeof mobileReceipt | null;
};
type Watch = {
  symbol: string;
  intent: Intent;
  started: number;
  until_ms: number | null;
  level: number | null;
  revision: string;
};
type Snapshot = { asof: number; active: Alert[]; history: Alert[]; watches: Watch[] };
type Plan = { path: string; body?: object; title: string; detail: string | (() => string); symbol: string; watch?: boolean };
type Props = {
  instruments: Instrument[];
  clock: number;
  initial: string;
  online: boolean;
  close: () => void;
  chart: (symbol: string) => void;
  jump: (s: string, t: number) => void;
};
type View = "进行中" | "近期触价";
type Kind = "价格区间" | "单一价格" | "重点监控";

function freshPrice(i: Instrument | undefined, clock: number, online: boolean) {
  const tick = i?.channels.tickers;
  if (
    !online ||
    !tick ||
    [tick.ts, tick.received].some((t) => !Number.isFinite(t) || clock - t < -1000 || clock - t >= 30000)
  )
    return null;
  const n = Number(tick.last);
  return Number.isFinite(n) && n > 0 ? n : null;
}

export default function MonitoringCenter({ instruments, clock, initial, online, close, chart, jump }: Props) {
  const modal = useRef<HTMLDialogElement>(null);
  const [seq, update] = useState(0),
    [view, setView] = useState<View>("进行中"),
    [kind, setKind] = useState<Kind>("价格区间");
  const [focus, select] = useState(initial),
    [plan, preview] = useState<Plan | null>(null);
  const [lower, setLower] = useState(""),
    [upper, setUpper] = useState(""),
    [target, setTarget] = useState("");
  const [intent, setIntent] = useState<Intent>("either"),
    [hours, setHours] = useState(4);
  const [busy, setBusy] = useState(false),
    [problem, setProblem] = useState(""),
    [message, show] = useState("");
  const submitting = useRef(false);
  const { value: data, error } = useFeed<Snapshot>("price-alerts?refresh=" + seq, 5000, false, true);
  const bySymbol = new Map(instruments.map((i) => [i.symbol, i]));
  const instrument = bySymbol.get(focus);
  const current = freshPrice(instrument, clock, online);
  const digits = priceDigits(instrument);
  const watched = data?.watches.find((w) => w.symbol === focus);
  const count = (data?.active.length || 0) + (data?.watches.length || 0);
  useEffect(() => {
    const d = modal.current!;
    d.showModal();
    return () => d.close();
  }, []);
  function clear() {
    preview(null);
    setLower("");
    setUpper("");
    setTarget("");
    setProblem("");
    show("");
  }
  function suggest(pct: number) {
    if (current === null) return;
    const tick = Number(instrument?.channels.instruments?.tickSz) || 10 ** -digits;
    const round = (n: number) => (Math.round(n / tick) * tick).toFixed(digits);
    setLower(round(current * (1 - pct / 100)));
    setUpper(round(current * (1 + pct / 100)));
    setProblem("");
    show("");
  }
  function review(next: Plan) {
    if (busy) return;
    setProblem("");
    show("");
    preview(next);
  }
  function draft() {
    if (current === null || !data || error) return;
    const path = "price-alerts/" + encodeURIComponent(focus);
    const valid = (s: string) =>
      /^(?:\d+(?:\.\d*)?|\.\d+)$/.test(s) && Number.isFinite(Number(s)) && Number(s) > 0;
    if (kind === "价格区间") {
      if (!valid(lower) || !valid(upper) || Number(lower) >= current || Number(upper) <= current)
        return setProblem("下界须低于最新价，上界须高于最新价。");
      review({
        symbol: focus,
        title: "设置两条一次性提醒",
        detail: () => "≤ " + lower + ui(" 或 ≥ ") + upper + ui(" USDT，分别触发。"),
        path: path + "/range/" + crypto.randomUUID(),
        body: { lower, upper },
      });
    } else if (kind === "单一价格") {
      if (!valid(target) || Number(target) === current) return setProblem("请填写不同于当前价的正数。");
      const up = Number(target) > current;
      review({
        symbol: focus,
        title: "设置一次性提醒",
        detail: (up ? "≥ " : "≤ ") + target + " USDT",
        path: path + "/" + crypto.randomUUID(),
        body: { target, direction: up ? "up" : "down" },
      });
    } else {
      if (target !== "" && !valid(target)) return setProblem("关键价须为正数，也可留空。");
      const end = hours > 0 ? Math.floor(clock + hours * 3600000) : null;
      review({
        symbol: focus,
        title: watched ? "更新重点监控" : "开启重点监控",
        detail: () =>
          ui(intentNames[intent]) +
          (target ? ui(" · 关键价 ") + target : "") +
          (end ? ui(" · 至 ") + beijingDateTime(end) + ui(" 北京时间") : ui(" · 持续")),
        path: "watches/" + encodeURIComponent(focus),
        body: {
          intent,
          level: target ? Number(target) : null,
          until_ms: end,
          expected_revision: watched?.revision || 0,
        },
        watch: true,
      });
    }
  }
  async function apply() {
    if (!plan || submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setProblem("");
    show("");
    try {
      const response = await fetch("/api/v1/" + plan.path, {
        method: plan.body ? "PUT" : "DELETE",
        headers: { "Content-Type": "application/json" },
        body: plan.body ? JSON.stringify(plan.body) : undefined,
        signal: AbortSignal.timeout(15000),
      });
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        setProblem(typeof result.detail === "string" ? result.detail : "保存未完成，请核对输入和最新状态。");
        if (response.status === 409 || response.status === 404) {
          preview(null);
          update((n) => n + 1);
        }
        return;
      }
      clear();
      setView("进行中");
      update((n) => n + 1);
      show(
        base(plan.symbol) +
          " " +
          ui(plan.body
            ? plan.watch
              ? "重点监控已保存"
              : "提醒已保存"
            : plan.watch
              ? "重点监控已停止"
              : "提醒已取消"),
      );
      window.dispatchEvent(new CustomEvent("atlas-monitor-change", { detail: plan.symbol }));
    } catch {
      setProblem("连接中断，结果待核对。请先刷新列表，再决定是否重试。");
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  function open(s: string, t?: number) {
    if (busy) return;
    close();
    if (t) jump(s, t);
    else chart(s);
  }
  const active =
    data?.active
      .map((a) => {
        const i = bySymbol.get(a.symbol),
          price = freshPrice(i, clock, online);
        return {
          a,
          price,
          distance: price !== null ? (Number(a.target) / price - 1) * 100 : null,
          digits: priceDigits(i),
        };
      })
      .sort((a, b) => Math.abs(a.distance ?? Infinity) - Math.abs(b.distance ?? Infinity)) || [];
  return (
    <dialog
      ref={modal}
      className="monitor-center"
      aria-label={ui("提醒中心")}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) close();
      }}
    >
      <div className="mc-main">
        <div className="mc-top">
          <BellRing size={18} />
          <h2>{ui("提醒中心")}</h2>
          <span>{data ? ui("服务节点 · ") + labelTime(data.asof) + ui(" 北京时间") : ui("正在读取服务节点")}</span>
          <button aria-label={ui("刷新提醒")} disabled={busy} onClick={() => update((n) => n + 1)}>
            <RefreshCw size={15} />
          </button>
          <button aria-label={ui("关闭提醒中心")} disabled={busy} onClick={close}>
            <X size={19} />
          </button>
        </div>
        <div className="mc-content">
          <section className="mc-tracker">
            <div className="mc-tabs">
              {(["进行中", "近期触价"] as const).map((k) => (
                <button key={k} aria-pressed={view === k} onClick={() => setView(k)}>
                  {ui(k)} <b>{data ? (k === "进行中" ? count : data.history.length) : "—"}</b>
                </button>
              ))}
            </div>
            {error && <p role="alert">{ui("读取失败，正在重试。暂时无法修改提醒。")}</p>}
            {!data && !error && <p>{ui("正在同步预警和监控…")}</p>}
            {data && view === "进行中" && (
              <>
                <div className="mc-heading">
                  {ui("价格预警")} <b>{data.active.length}</b>
                  <small>{ui("按距目标的幅度排列")}</small>
                </div>
                {!!active.length && (
                  <div className="mc-row mc-labels">
                    <span>{ui("合约")}</span>
                    <span>{ui("最新价")}</span>
                    <span>{ui("目标价")}</span>
                    <span>{ui("距目标")}</span>
                    <span />
                  </div>
                )}
                {active.map(({ a, price, distance, digits }) => (
                  <div className="mc-row" key={a.id}>
                    <button
                      className="mc-jump"
                      title={ui("查看实时图表")}
                      disabled={busy}
                      onClick={() => open(a.symbol)}
                    >
                      {base(a.symbol)} <ExternalLink size={12} />
                    </button>
                    <span>{fmt(price, digits)}</span>
                    <span>
                      {a.direction === "up" ? "≥" : "≤"} {a.target}
                    </span>
                    <b className={distance === null ? "" : distance > 0 ? "pos" : distance < 0 ? "neg" : ""}>
                      {pct(distance)}
                    </b>
                    <button
                      className="mc-abort"
                      disabled={busy || !!error || !!plan}
                      onClick={() =>
                        review({
                          symbol: a.symbol,
                          title: "取消价格预警",
                          detail: (a.direction === "up" ? "≥ " : "≤ ") + a.target + " USDT",
                          path: "price-alerts/" + a.symbol + "/" + a.id,
                        })
                      }
                    >
                      {ui("取消")}
                    </button>
                  </div>
                ))}
                {!active.length && <p>{ui("还没有等待触价的提醒。可以在右侧设置上下界，或在合约图上选价。")}</p>}
                <div className="mc-heading">
                  {ui("重点监控")} <b>{data.watches.length}</b>
                  <small>{ui("服务器持续检查波动与关键价")}</small>
                </div>
                {data.watches.map((w) => (
                  <div className="mc-row mc-watch" key={w.symbol}>
                    <button className="mc-jump" disabled={busy} onClick={() => open(w.symbol)}>
                      {base(w.symbol)} <ExternalLink size={12} />
                    </button>
                    <span>{ui(intentNames[w.intent])}</span>
                    <span>{w.level != null ? ui("关键价 ") + w.level : ui("未设关键价")}</span>
                    <span>{w.until_ms ? beijingDateTime(w.until_ms).slice(5) + ui(" 到期") : ui("持续")}</span>
                    <button
                      className="mc-abort"
                      disabled={!!plan || busy || !!error}
                      onClick={() =>
                        review({
                          symbol: w.symbol,
                          title: "停止重点监控",
                          detail: intentNames[w.intent],
                          path: "watches/" + w.symbol + "?revision=" + encodeURIComponent(w.revision),
                          watch: true,
                        })
                      }
                    >
                      {ui("停止")}
                    </button>
                  </div>
                ))}
                {!data.watches.length && <p>{ui("当前没有重点监控。在右侧选择「重点监控」设置方向和有效时间。")}</p>}
                <aside>
                  {ui("报价与目标价均以 USDT 计。价格刷新时距离会变化，触发由服务器判定。")}
                  <br />
                  {ui("点击合约名称查看实时 K 线。关闭浏览器后，已保存的提醒继续有效。")}
                </aside>
              </>
            )}
            {data && view === "近期触价" && (
              <>
                <div className="mc-heading">
                  {ui("触价记录")}<small>{ui("最近 40 条 · 点击合约回看当时 K 线")}</small>
                </div>
                {!data.history.length && <p>{ui("暂时没有触价记录。")}</p>}
                {data.history.map((a) => (
                  <div key={a.id} className="mc-hit">
                    <button
                      className="mc-jump"
                      disabled={busy}
                      onClick={() => open(a.symbol, a.triggered_at || undefined)}
                    >
                      {base(a.symbol)} <ExternalLink size={12} />
                    </button>
                    <span>
                      {a.direction === "up" ? "≥" : "≤"} {a.target}
                      <small>{ui("触价")} {ui(a.hit_price || "—")}</small>
                    </span>
                    <span>
                      {a.triggered_at ? beijingDateTime(a.triggered_at, true) : "—"}
                      <small>{ui("北京时间")}</small>
                    </span>
                    <span>
                      {ui(delivery[a.state] ?? "回执待核对")}
                      {a.bark_state && <small>{ui(mobileReceipt[a.bark_state])}</small>}
                    </span>
                  </div>
                ))}
                <aside>{ui("已接收表示服务返回接收确认。实际通知以客户端显示为准。")}</aside>
              </>
            )}
          </section>
          <div className="mc-compose">
            {plan ? (
              <div className="mc-confirm">
                <h3>{ui(plan.title)}</h3>
                <strong>{base(plan.symbol)} / USDT</strong>
                <p>{typeof plan.detail === "function" ? plan.detail() : ui(plan.detail)}</p>
                <p>{ui("仅更改服务节点上的提醒和监控，不会提交交易。")}</p>
                <button type="button" className="mc-primary" disabled={busy || !!error} onClick={apply}>
                  {busy ? ui("正在保存…") : ui(plan.body ? "确认保存" : plan.watch ? "确认停止" : "确认取消")}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    preview(null);
                    setProblem("");
                  }}
                >
                  {ui("返回")}
                </button>
              </div>
            ) : (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  draft();
                }}
              >
                <h3>{ui("设置提醒")}</h3>
                <label>
                  {ui("永续合约")}
                  <select
                    value={focus}
                    onChange={(e) => {
                      select(e.target.value);
                      clear();
                    }}
                  >
                    {symbols.map((s) => (
                      <option key={s} value={s}>
                        {base(s)} · {ui(instrumentName(s))}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="mc-tick">
                  <span>{ui("最新价")}</span>
                  <b>{fmt(current, digits)}</b>
                  <small>USDT</small>
                </div>
                <div className="mc-kind">
                  {(["价格区间", "单一价格", "重点监控"] as const).map((k) => (
                    <button
                      key={k}
                      type="button"
                      aria-pressed={kind === k}
                      onClick={() => {
                        setKind(k);
                        clear();
                      }}
                    >
                      {ui(k)}
                    </button>
                  ))}
                </div>
                {kind === "价格区间" ? (
                  <>
                    <div className="mc-fill">
                      {[1, 2, 5].map((k) => (
                        <button type="button" key={k} disabled={current === null} onClick={() => suggest(k)}>
                          ±{k}%
                        </button>
                      ))}
                    </div>
                    <label>
                      {ui("下界 · 跌到")}
                      <input
                        required
                        inputMode="decimal"
                        value={lower}
                        placeholder={ui("下界价格")}
                        onChange={(e) => setLower(e.target.value.trim())}
                      />
                    </label>
                    <label>
                      {ui("上界 · 涨到")}
                      <input
                        required
                        inputMode="decimal"
                        value={upper}
                        placeholder={ui("上界价格")}
                        onChange={(e) => setUpper(e.target.value.trim())}
                      />
                    </label>
                    <p>{ui("上下界一起保存，分别提醒一次。触发其中一边后，另一边仍然有效。")}</p>
                  </>
                ) : kind === "单一价格" ? (
                  <>
                    <label>
                      {ui("目标价")}
                      <input
                        required
                        inputMode="decimal"
                        value={target}
                        placeholder={ui("提醒价格")}
                        onChange={(e) => setTarget(e.target.value.trim())}
                      />
                    </label>
                    <p>{ui("系统根据最新成交价判断触发方向。触价时只提醒一次。")}</p>
                  </>
                ) : (
                  <>
                    <label>
                      {ui("关注方向")}
                      <select value={intent} onChange={(e) => setIntent(e.target.value as Intent)}>
                        {(Object.keys(intentNames) as Intent[]).map((k) => (
                          <option value={k} key={k}>
                            {ui(intentNames[k])}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      {ui("关键价 · 可选")}
                      <input
                        inputMode="decimal"
                        value={target}
                        placeholder={ui("只监控波动可留空")}
                        onChange={(e) => setTarget(e.target.value.trim())}
                      />
                    </label>
                    <label>
                      {ui("持续时间")}
                      <select value={hours} onChange={(e) => setHours(Number(e.target.value))}>
                        {[1, 4, 12, 24, 0].map((h) => (
                          <option value={h} key={h}>
                            {h ? h + ui(" 小时") : ui("持续监控")}
                          </option>
                        ))}
                      </select>
                    </label>
                    <p>
                      {watched
                        ? ui("该合约已在监控。保存会替换现有设置。")
                        : ui("出现符合条件的市场异动时提醒，可随时停止。")}
                    </p>
                  </>
                )}
                {current === null && <p role="alert">{ui("等待新鲜报价")}</p>}
                <button className="mc-primary" type="submit" disabled={current === null || !data || !!error}>
                  {ui("查看设置")}
                </button>
              </form>
            )}
            {problem && <p role="alert">{ui(problem)}</p>}
            {message && <p role="status">{message}</p>}
          </div>
        </div>
      </div>
    </dialog>
  );
}
