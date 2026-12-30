"use client";
import { ui } from "./language";
import { beijingDateTime, parseBeijingInput } from "./time";
import { useState } from "react";
import { type Instrument, fmt, base, priceDigits } from "./types";
import { useFeed } from "./data";
import { Help } from "./help";
type Cross = {
  regime?: string;
  vol_ratio?: number;
  samples: number;
  window: number;
  end: number;
  start: number;
  metrics: Record<string, number | null> | null;
  rolling?: {
    ts: number;
    beta: number;
    pearson: number | null;
    spearman: number | null;
    residual_bp: number;
    z: number | null;
  }[];
  points: { primary: number; secondary: number }[];
};
type Settings = {
  equity: number;
  risk_pct: number;
  daily_pct: number;
  daily_loss: number;
  loss_streak?: number | null;
  gross_cap?: number | null;
  side_cap?: number | null;
  streak_cap?: number | null;
  cooldown_until: number | null;
};
type Pos = {
  id: string;
  symbol: string;
  side: string;
  contracts: number;
  entry: number;
  stop: number;
  pnl: number | null;
  exposure: number | null;
  at_risk: number | null;
  note: string;
};
type Risk = {
  asof: number;
  calendar: { title: string; scheduled: number; url: string; author: string }[];
  settings: Settings | null;
  positions: Pos[];
  history: {
    id: number;
    at: number;
    action: string;
    record: Record<string, unknown>;
  }[];
};
function Metrics({ rows }: { rows: [string, string][] }) {
  return (
    <div className="metric-ribbon">
      {rows.map(([k, v]) => (
        <div key={k}>
          <small>
            <Help term={k} />
          </small>
          <strong>{ui(v)}</strong>
        </div>
      ))}
    </div>
  );
}
export function CrossDesk() {
  const [win, setWin] = useState("120");
  const [method, setMethod] = useState("pearson"),
    [trace, setTrace] = useState<
      "beta" | "residual_bp" | "z" | "pearson" | "spearman"
    >("z");
  const { value: v, error } = useFeed<Cross>(
    "cross-asset?window=" + win,
    12000,
  );
  return (
    <section className="desk-sheet">
      <div className="desk-head">
        <h2>
          {ui("基准 / 对照")} <small>{ui("永续合约联动")}</small>
        </h2>
        <select value={win} onChange={(e) => setWin(e.target.value)}>
          {[30, 60, 120, 360, 1440].map((w) => (
            <option key={w} value={w}>
              {w} {ui("分钟")}
            </option>
          ))}
        </select>
      </div>
      <Metrics
        rows={[
          ["Pearson", fmt(v?.metrics?.pearson, 3)],
          ["Spearman", fmt(v?.metrics?.spearman, 3)],
          ["Beta · 对照 / 基准", fmt(v?.metrics?.beta, 3)],
          ["残差 Z", fmt(v?.metrics?.z, 2)],
        ]}
      />
      <div className="compare-plot">
        <div className="legend">
          {ui("归一化价格 · 起点 100")}　<span className="btc-line">{ui("━ 基准")}</span>　
          <span className="nv-line">{ui("━ 对照")}</span>
        </div>
        <Comparison points={v?.points || []} />
      </div>
      <div className="detail-meta">
        {error ? ui(error) : ui("连续收盘样本 ") + (v?.samples ?? 0) + " / " + win}
        　{ui("· 北京时间")} {v?.end ? beijingDateTime(v.end) : "—"}　{ui("· 1 分钟对数收益")}
      </div>
      <div className="definition-grid">
        <div>
          {ui("对照 短窗波动 / 基准")}{" "}
          <b>
            {fmt(v?.vol_ratio)}×　
            {v?.regime === "elevated"
              ? ui("高波动")
              : v?.regime === "quiet"
                ? ui("低波动")
                : v?.regime === "normal"
                  ? ui("常态")
                  : "—"}
          </b>
        </div>
        <div>
          {ui("残差口径")} <b>{ui("前窗拟合 / 最新收盘检验")}</b>
        </div>
        <div>
          {ui("基准 领先一分钟")} <b>{fmt(v?.metrics?.primary_leads, 3)}</b>
        </div>
        <div>
          {ui("对照 领先一分钟")} <b>{fmt(v?.metrics?.secondary_leads, 3)}</b>
        </div>
      </div>
      <div className="pair-panels">
        <section>
          <div className="desk-head">
            <h3>{ui("相关性矩阵")}</h3>
            <select
              aria-label={ui("相关系数")}
              value={method}
              onChange={(e) => setMethod(e.target.value)}
            >
              <option value="pearson">Pearson</option>
              <option value="spearman">Spearman</option>
            </select>
          </div>
          <table className="matrix">
            <thead>
              <tr>
                <th></th>
                <th>{ui("基准")}</th>
                <th>{ui("对照")}</th>
              </tr>
            </thead>
            <tbody>
              {["基准", "对照"].map((s, i) => (
                <tr key={s}>
                  <th>{ui(s)}</th>
                  {["基准", "对照"].map((n, j) => {
                    const val =
                      v?.metrics?.[
                        i === j ? (i === 0 ? "self_primary" : "self_secondary") : method
                      ];
                    return (
                      <td
                        key={n}
                        style={
                          val != null
                            ? {
                                backgroundColor:
                                  val < 0
                                    ? "rgba(200,71,101," +
                                      Math.abs(val) * 0.28 +
                                      ")"
                                    : "rgba(40,165,112," +
                                      Math.abs(val) * 0.28 +
                                      ")",
                              }
                            : {}
                        }
                      >
                        {fmt(val, 3)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="detail-meta">
            {ui("稳定性 · 前半窗 Pearson")} {fmt(v?.metrics?.early_pearson, 3)} {ui("／ 后半窗")} {fmt(v?.metrics?.late_pearson, 3)}　{ui("差值")}{" "}
            {fmt(v?.metrics?.correlation_change, 3)}
          </div>
        </section>
        <section>
          <div className="desk-head">
            <h3>{ui("滚动回归")}</h3>
            <select
              aria-label={ui("回归序列")}
              value={trace}
              onChange={(e) => setTrace(e.target.value as typeof trace)}
            >
              <option value="z">{ui("残差 Z")}</option>
              <option value="residual_bp">{ui("残差 (bp)")}</option>
              <option value="beta">Beta</option>
              <option value="pearson">Pearson</option>
              <option value="spearman">Spearman</option>
            </select>
          </div>
          <RollingPlot rows={v?.rolling || []} field={trace} />
          <div className="detail-meta">
            {ui("最新残差")} {fmt(v?.metrics?.residual_bp, 2)} {ui("bp · 观察阈值 |Z| ≥ 2 ·")}　
            {v?.metrics?.z == null
              ? ui("样本不足")
              : Math.abs(v.metrics.z) >= 2
                ? ui("超出观察阈值")
                : ui("阈值内")}
          </div>
        </section>
      </div>
      <p className="detail-meta">
        {ui("两个 Binance 永续按同一分钟的收盘价配对。任一合约缺少收盘价时重置窗口；股票现货休市时段的永续报价仍按实际成交统计。")}
      </p>
      {!v?.metrics && (
        <div className="empty">{ui("窗口内连续配对样本不足或价格无变动。")}</div>
      )}

    </section>
  );
}
function RollingPlot({
  rows,
  field,
}: {
  rows: NonNullable<Cross["rolling"]>;
  field: "z" | "residual_bp" | "beta" | "pearson" | "spearman";
}) {
  const points = rows.filter((r) => r[field] != null);
  if (points.length < 2) return <div className="empty">{ui("等待连续历史窗口")}</div>;
  const values = points.map((p) => p[field]!),
    lo = Math.min(...values, ...(field === "z" ? [-2] : [])),
    hi = Math.max(...values, ...(field === "z" ? [2] : []));
  const start = points[0].ts,
    end = points[points.length - 1].ts,
    y = (n: number) => 110 - (100 * (n - lo)) / (hi - lo || 1);
  return (
    <>
      <svg
        className="roll-chart"
        aria-label={ui("滚动回归走势")}
        viewBox="0 0 360 120"
        preserveAspectRatio="none"
      >
        {(field === "z" ? [-2, 0, 2] : []).map((n) => (
          <line
            key={n}
            x1={0}
            x2={360}
            y1={y(n)}
            y2={y(n)}
            stroke="var(--line)"
            strokeDasharray="4 3"
          />
        ))}
        <polyline
          fill="none"
          stroke="currentColor"
          vectorEffect="non-scaling-stroke"
          points={points
            .map((r) =>
              [(360 * (r.ts - start)) / (end - start || 1), y(r[field]!)].join(
                ",",
              ),
            )
            .join(" ")}
        />
      </svg>
      <div className="roll-scale">
        <span>{beijingDateTime(start)} {ui("北京时间")}</span>
        <span>
          {fmt(lo, 2)} … {fmt(hi, 2)}
        </span>
      </div>
    </>
  );
}
function Comparison({ points }: { points: Cross["points"] }) {
  if (points.length < 2) return <div className="empty">{ui("等待连续配对数据")}</div>;
  const all = points.flatMap((p) => [p.primary, p.secondary]),
    low = Math.min(...all),
    range = Math.max(...all) - low || 1;
  return (
    <svg
      className="pair-chart"
      viewBox="0 0 800 180"
      preserveAspectRatio="none"
      aria-label={ui("基准 与 对照 同尺度归一化价格")}
    >
      {[0, 45, 90, 135, 180].map((y) => (
        <line key={y} x1={0} x2={800} y1={y} y2={y} stroke="var(--line)" />
      ))}
      {(["primary", "secondary"] as const).map((k) => (
        <polyline
          key={k}
          className={k === "primary" ? "btc-line" : "nv-line"}
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          vectorEffect="non-scaling-stroke"
          points={points
            .map((p, i) =>
              [
                (i * 800) / (points.length - 1),
                175 - ((p[k] - low) / range) * 170,
              ].join(","),
            )
            .join(" ")}
        />
      ))}
    </svg>
  );
}
export function ManualLedger({ instruments }: { instruments: Instrument[] }) {
  const digitsBySymbol = new Map(instruments.map((i) => [i.symbol, priceDigits(i)]));
  const [rev, setRev] = useState(0),
    [msg, setMsg] = useState(""),
    [edit, setEdit] = useState<Pos | null>(null);
  const { value: v, error } = useFeed<Risk>("risk?r=" + rev, 10000);
  const settings = v?.settings;
  async function write(path: string, method: string, data?: unknown) {
    const res = await fetch("/api/v1/risk/" + path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: data ? JSON.stringify(data) : undefined,
    });
    if (!res.ok) {
      const b = await res.json();
      throw Error(
        typeof b.detail === "string" ? b.detail : "请检查输入值和止损方向",
      );
    }
    setRev((r) => r + 1);
    setMsg("记录已保存");
  }
  const save = (fn: () => Promise<void>) =>
    void fn().catch((e) => setMsg(String(e.message)));
  const total = (key: "at_risk" | "exposure" | "pnl") =>
    v?.positions.every((p) => p[key] != null)
      ? v.positions.reduce((a, p) => a + Number(p[key]), 0)
      : null;
  const exposures = v?.positions.map((p) => p.exposure);
  const sideTotal = (sign: number) =>
    exposures && exposures.every((n) => n != null)
      ? exposures.reduce<number>(
          (sum, n) => sum + Math.max(0, sign * Number(n)),
          0,
        )
      : null;
  const longs = sideTotal(1),
    shorts = sideTotal(-1),
    gross = longs != null && shorts != null ? longs + shorts : null;
  const breaches: string[] = [];
  if (gross != null && settings?.gross_cap && gross > settings.gross_cap)
    breaches.push("总敞口超限");
  if (
    longs != null &&
    shorts != null &&
    settings?.side_cap &&
    Math.max(longs, shorts) > settings.side_cap
  )
    breaches.push("同向敞口超限");
  if (
    settings?.streak_cap &&
    settings.loss_streak != null &&
    settings.loss_streak >= settings.streak_cap
  )
    breaches.push("已达连续亏损阈值");
  if (
    settings &&
    settings.daily_loss >= (settings.equity * settings.daily_pct) / 100
  )
    breaches.push("已达当日亏损上限");
  return (
    <div className="desk-sheet">
      <Metrics
        rows={[
          ["手工净值 (USDT)", fmt(settings?.equity)],
          ["总名义敞口 (USDT)", fmt(gross)],
          ["净敞口 (USDT)", fmt(total("exposure"))],
          [
            "名义杠杆",
            gross != null && settings
              ? fmt(gross / settings.equity) + "×"
              : "—",
          ],
          ["多头 / 空头 (USDT)", fmt(longs) + " / " + fmt(shorts)],
          ["止损风险 (USDT)", fmt(total("at_risk"))],
          ["浮动盈亏 (USDT)", fmt(total("pnl"))],
        ]}
      />
      {!!breaches.length && (
        <p role="status" className="neg">
          {ui(breaches.join("　·　"))}
        </p>
      )}
      <h3>{ui("宏观日程风险 · 北京时间")}</h3>
      {v &&
        (v.calendar.length ? (
          v.calendar.map((e) => (
            <p key={e.scheduled + e.title} className="detail-meta">
              {Math.abs(e.scheduled - v.asof) <= 1800000
                ? ui("事件前后 30 分钟")
                : ui("未来 24 小时")}
              　{beijingDateTime(e.scheduled)}　
              <a href={e.url} target="_blank" rel="noreferrer">
                {e.title} ↗
              </a>
              　{e.author}
            </p>
          ))
        ) : (
          <p className="detail-meta">{ui("已接入日历在观察窗口内暂无日程")}</p>
        ))}
      <h2>{ui("手工测算参数")}</h2>
      {v && (
        <form
          key={"settings" + rev}
          className="desk-form discipline-parameters"
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            const dt = String(f.get("cooldown") || "");
            save(() =>
              write("settings", "PUT", {
                ...Object.fromEntries(
                  ["equity", "risk_pct", "daily_pct", "daily_loss"].map((k) => [
                    k,
                    Number(f.get(k)),
                  ]),
                ),
                ...Object.fromEntries(
                  ["gross_cap", "side_cap", "streak_cap", "loss_streak"].map(
                    (k) => [k, f.get(k) ? Number(f.get(k)) : null],
                  ),
                ),
                cooldown_until: dt ? parseBeijingInput(dt) : null,
              }),
            );
          }}
        >
          {(
            [
              ["equity", "手工净值 (USDT)"],
              ["risk_pct", "单笔风险上限 (%)"],
              ["daily_pct", "当日损失上限 (%)"],
              ["daily_loss", "手工当日损失 (USDT，北京时间 08:00 起)"],
            ] as const
          ).map(([k, n]) => (
            <label key={k}>
              {ui(n)}
              <input
                type="number"
                required
                min={k === "daily_loss" ? 0 : 0.000001}
                step="any"
                name={k}
                defaultValue={settings?.[k] ?? ""}
              />
            </label>
          ))}
          {(
            [
              ["gross_cap", "总敞口上限 (USDT)"],
              ["side_cap", "同向敞口上限 (USDT)"],
              ["streak_cap", "连续亏损提醒阈值"],
              ["loss_streak", "手工连续亏损次数"],
            ] as const
          ).map(([k, label]) => (
            <label key={k}>
              {ui(label)}
              <input
                name={k}
                type="number"
                min={
                  k === "loss_streak" ? 0 : k === "streak_cap" ? 1 : 0.000001
                }
                step={k.includes("streak") ? 1 : "any"}
                defaultValue={settings?.[k] ?? ""}
              />
            </label>
          ))}
          <label>
            {ui("冷静期至 (北京时间)")}
            <input
              type="datetime-local"
              name="cooldown"
              defaultValue={
                settings?.cooldown_until
                  ? beijingDateTime(settings.cooldown_until).replace(" ", "T")
                  : ""
              }
            />
          </label>
          <button className="primary">{ui("保存纪律")}</button>
        </form>
      )}
      {settings && (
        <p className="detail-meta">
          {ui("当日剩余损失额度")}{" "}
          {fmt(
            (settings.equity * settings.daily_pct) / 100 - settings.daily_loss,
          )}{" "}
          USDT　·　
          {settings.cooldown_until && settings.cooldown_until > Date.now()
            ? ui("冷静期内")
            : ui("冷静期未生效")}
        </p>
      )}
      <h2>{edit ? ui("修改仓位记录") : ui("手工仓位记录")}</h2>
      <form
        key={edit?.id || "new" + rev}
        className="desk-form"
        onSubmit={(e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          save(async () => {
            await write(
              "positions/" + (edit?.id || crypto.randomUUID()),
              "PUT",
              {
                ...Object.fromEntries(f),
                contracts: Number(f.get("contracts")),
                entry: Number(f.get("entry")),
                stop: Number(f.get("stop")),
              },
            );
            setEdit(null);
          });
        }}
      >
        <label>
          {ui("合约")}
          <select name="symbol" defaultValue={edit?.symbol}>
            {instruments.map((i) => (
              <option key={i.symbol}>{i.symbol}</option>
            ))}
          </select>
        </label>
        <label>
          {ui("方向")}
          <select name="side" defaultValue={edit?.side}>
            <option value="long">{ui("多头")}</option>
            <option value="short">{ui("空头")}</option>
          </select>
        </label>
        {(
          [
            ["contracts", "数量 (基础资产)"],
            ["entry", "入场价"],
            ["stop", "止损价"],
          ] as const
        ).map(([k, n]) => (
          <label key={k}>
            {ui(n)}
            <input
              required
              name={k}
              min="0.00000001"
              step="any"
              type="number"
              defaultValue={edit?.[k]}
            />
          </label>
        ))}
        <label>
          {ui("复盘备注")}
          <input name="note" maxLength={2000} defaultValue={edit?.note} />
        </label>
        <button className="primary">{ui("保存记录")}</button>
        {edit && (
          <button type="button" onClick={() => setEdit(null)}>
            {ui("取消修改")}
          </button>
        )}
      </form>
      <p role="status">{ui(error || msg)}</p>
      <div className="asset-table">
        <table>
          <thead>
            <tr>
              {[
                "合约",
                "方向 / 基础单位",
                "入场 / 止损",
                "止损风险",
                "浮动盈亏",
                "纪律",
                "复盘记录",
                "",
              ].map((k) => (
                <th key={k}>{ui(k)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {v?.positions.map((p) => (
              <tr key={p.id}>
                <td>{base(p.symbol)}</td>
                <td>
                  {ui(p.side)} / {p.contracts}
                </td>
                <td>
                  {fmt(p.entry, digitsBySymbol.get(p.symbol))} /{" "}
                  {fmt(p.stop, digitsBySymbol.get(p.symbol))}
                </td>
                <td>{fmt(p.at_risk)}</td>
                <td>{fmt(p.pnl)}</td>
                <td>
                  {settings && p.at_risk != null
                    ? p.at_risk > (settings.equity * settings.risk_pct) / 100
                      ? ui("超单笔限额")
                      : ui("限额内")
                    : ui("待配置")}
                </td>
                <td>{p.note}</td>
                <td>
                  <button onClick={() => setEdit(p)}>{ui("修改")}</button>
                  <button
                    onClick={() =>
                      save(() => write("positions/" + p.id, "DELETE"))
                    }
                  >
                    {ui("归档")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!v?.positions.length && <div className="empty">{ui("暂无手工仓位")}</div>}
      </div>
      <h3>{ui("修改记录")}</h3>
      {v?.history.slice(0, 12).map((r) => (
        <details key={r.id}>
          <summary>
            {beijingDateTime(r.at)}　{ui(r.action)}
          </summary>
          <pre>
            {JSON.stringify(
              r.record,
              (key, value) =>
                key === "cooldown_until" && typeof value === "number"
                  ? beijingDateTime(value, true) + " 北京时间"
                  : value,
              2,
            )}
          </pre>
        </details>
      ))}
    </div>
  );
}
