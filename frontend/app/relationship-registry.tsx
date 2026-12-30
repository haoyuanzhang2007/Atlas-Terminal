"use client";
import { ui } from "./language";
import { beijingDateTime } from "./time";
import { useState, type FormEvent } from "react";
import { useFeed } from "./data";
import { fmt } from "./types";
import { primarySymbol, secondarySymbol, symbols } from "./instruments";
type Config = {
  name: string;
  instrument_a: string;
  instrument_b: string;
  relationship_type: string;
  expected_direction: string;
  lookback_window: number;
  sampling_interval: number;
  min_correlation: number;
  max_residual_z: number;
  weight_a: number;
  enabled: boolean;
};
type Item = { id: string; revision: number; config: Config; updated: number };
type Reading = {
  revision: number;
  config: Config;
  state: string;
  samples?: number;
  required?: number;
  start?: number;
  end?: number;
  metrics?: Record<string, number | null>;
  flags?: string[];
};
const kinds: Record<string, string> = {
  positive: "正相关",
  negative: "负相关",
  beta: "Beta 对冲",
  theme: "同主题",
  premium: "永续 / 指数基差",
  spread: "跨交易所价差",
  basket: "自定义双资产篮子",
};
const names: Record<string, string> = {
  within: "阈值内",
  outside: "超出阈值",
  undefined: "波动或方差不足",
  insufficient: "连续样本不足",
  source_unavailable: "等待标的数据源",
  disabled: "已停用",
};
const metricNames: Record<string, string> = {
  z: "偏离 Z",
  pearson: "Pearson",
  spearman: "Spearman",
  beta: "Beta（B 对 A）",
  basis_bp: "基差 (bp)",
  spread_bp: "价差 (bp)",
  basket_return_pct: "篮子收益 (%)",
  residual_bp: "残差 (bp)",
};
const primary = "binance:" + primarySymbol,
  secondary = "binance:" + secondarySymbol;
const swaps = symbols.map((s) => "binance:" + s);
function indexFor(swap: string) {
  return swap.replace("binance:", "binance-index:");
}
const initial: Config = {
  name: "",
  instrument_a: primary,
  instrument_b: secondary,
  relationship_type: "beta",
  expected_direction: "either",
  lookback_window: 120,
  sampling_interval: 1,
  min_correlation: 0.3,
  max_residual_z: 2,
  weight_a: 0.5,
  enabled: true,
};

export default function RelationshipRegistry() {
  const [rev, setRev] = useState(0),
    [selected, setSelected] = useState(""),
    [edit, setEdit] = useState<Item | null>(null),
    [busy, setBusy] = useState(false),
    [msg, setMsg] = useState(""),
    [history, setHistory] = useState(false);
  const list = useFeed<Item[]>("relationships?r=" + rev, 30000);
  const current = list.value?.find((x) => x.id === selected) || list.value?.[0];
  const reading = useFeed<Reading>(
    current
      ? "relationships/" + current.id + "/reading?r=" + current.revision
      : null,
    15000,
  );
  const versions = useFeed<
    {
      revision: number;
      updated: number;
      actor: string;
      action: string;
      config: Config;
    }[]
  >(
    current && history
      ? "relationships/" + current.id + "/versions?r=" + current.revision
      : null,
    60000,
  );
  const config = edit?.config || initial;
  function update(delta: Partial<Config>) {
    if (edit) setEdit({ ...edit, config: { ...edit.config, ...delta } });
  }
  async function write(item: Item, method: string) {
    if (busy) return;
    setBusy(true);
    setMsg("");
    try {
      const r = await fetch(
        "/api/v1/relationships/" + item.id + "?revision=" + item.revision,
        {
          method,
          headers: { "Content-Type": "application/json" },
          body: method === "PUT" ? JSON.stringify(item.config) : undefined,
        },
      );
      if (!r.ok) {
        if (r.status === 409) {
          setRev((n) => n + 1);
          throw Error("记录已变更，请关闭编辑并重新载入。");
        }
        const info = await r.json();
        throw Error(
          typeof info.detail === "string"
            ? info.detail
            : "请检查标的、窗口、方向及阈值。",
        );
      }
      setSelected(method === "PUT" ? item.id : "");
      setEdit(null);
      setRev((n) => n + 1);
      setMsg(method === "PUT" ? "已保存版本" : "关系已归档");
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "请求失败");
    } finally {
      setBusy(false);
    }
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (edit) void write(edit, "PUT");
  }
  return (
    <section className="relation-registry">
      <div className="desk-head">
        <h3>{ui("关注关系")}</h3>
        <button
          onClick={() => {
            setEdit({
              id: crypto.randomUUID(),
              revision: 0,
              updated: 0,
              config: { ...initial },
            });
            setMsg("");
          }}
        >
          {ui("新建关系")}
        </button>
      </div>
      {list.error && <p role="alert">{ui(list.error)}</p>}
      {list.value && !list.value.length && !edit && (
        <p className="detail-meta">{ui("尚未保存关系")}</p>
      )}
      {current && (
        <>
          <div className="trade-toolbar">
            <select
              aria-label={ui("已存关系")}
              value={current.id}
              onChange={(e) => {
                setSelected(e.target.value);
                setEdit(null);
              }}
            >
              {list.value?.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.config.name} · v{r.revision}
                </option>
              ))}
            </select>
            <button
              disabled={busy}
              onClick={() => {
                setEdit(current);
                setMsg("");
              }}
            >
              {ui("编辑关系")}
            </button>
            <button
              onClick={() => setHistory(!history)}
              aria-expanded={history}
            >
              {ui("版本记录")}
            </button>
          </div>
          <p>
            {ui(kinds[current.config.relationship_type])}　
            {ui(current.config.instrument_a)} / {ui(current.config.instrument_b)}
          </p>
          {reading.error && <small role="alert">{ui(reading.error)}</small>}
          {reading.value && (
            <>
              <p className="detail-meta">
                {ui(names[reading.value.state])}　
                {reading.value.samples != null &&
                  ui("连续样本 ") +
                    reading.value.samples +
                    " / " +
                    reading.value.required}
                　
                {reading.value.end &&
                  ui("截至 ") +
                    beijingDateTime(reading.value.end) +
                    ui(" 北京时间（桶起点）")}
              </p>
              {!!Object.keys(reading.value.metrics || {}).length && (
                <div className="definition-grid">
                  {Object.entries(reading.value.metrics || {}).map(([k, v]) => (
                    <div key={k}>
                      <small>{ui(metricNames[k] || k)}</small>
                      <b>{fmt(v, 3)}</b>
                    </div>
                  ))}
                </div>
              )}
              {reading.value.flags?.length ? (
                <p className="detail-meta">{ui(reading.value.flags.join(" · "))}</p>
              ) : null}
            </>
          )}
          {history && (
            <div className="relation-versions">
              {versions.error ||
                versions.value?.map((v) => (
                  <p key={v.revision}>
                    v{v.revision}　{beijingDateTime(v.updated)} {ui("北京时间")}　
                    {v.actor === "workspace-owner"
                      ? ui("本机工作台")
                      : v.actor === "system-default"
                        ? ui("系统预设")
                        : v.actor}{" "}
                    · {v.config.name} · {v.config.lookback_window} ×{" "}
                    {v.config.sampling_interval}m · |Z|{" "}
                    {fmt(v.config.max_residual_z)}
                  </p>
                ))}
            </div>
          )}
        </>
      )}
      {edit && (
        <form className="desk-form" onSubmit={submit}>
          <label>
            {ui("关系名称")}
            <input
              required
              maxLength={64}
              value={config.name}
              onChange={(e) => update({ name: e.target.value })}
            />
          </label>
          <label>
            {ui("关系类型")}
            <select
              value={config.relationship_type}
              aria-label={ui("关系类型")}
              onChange={(e) => {
                const v = e.target.value;
                const swap = swaps.includes(config.instrument_a)
                  ? config.instrument_a
                  : primary;
                update({
                  relationship_type: v,
                  expected_direction: ["positive", "negative"].includes(v)
                    ? v
                    : config.expected_direction,
                  ...(v === "premium"
                    ? { instrument_a: swap, instrument_b: indexFor(swap) }
                    : config.relationship_type === "premium"
                      ? { instrument_b: swap === primary ? secondary : primary }
                      : {}),
                });
              }}
            >
              {Object.entries(kinds).map(([k, v]) => (
                <option value={k} key={k}>
                  {ui(v)}
                </option>
              ))}
            </select>
          </label>
          {(["instrument_a", "instrument_b"] as const).map((k, i) => (
            <label key={k}>
              {ui("标的")} {i ? "B" : "A"}
              {config.relationship_type === "premium" && !i ? (
                <select
                  aria-label={ui("标的 A")}
                  value={config.instrument_a}
                  onChange={(e) =>
                    update({
                      instrument_a: e.target.value,
                      instrument_b: indexFor(e.target.value),
                    })
                  }
                >
                  {swaps.map((s) => (
                    <option key={s} value={s}>
                      {ui(s)}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  required
                  readOnly={config.relationship_type === "premium"}
                  list="relationship-instruments"
                  maxLength={70}
                  value={config[k]}
                  onChange={(e) => update({ [k]: e.target.value })}
                />
              )}
            </label>
          ))}
          <datalist id="relationship-instruments">
            {[...swaps, ...swaps.map(indexFor)].map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
          <label>
            {ui("预期方向")}
            <select
              aria-label={ui("预期方向")}
              disabled={["positive", "negative"].includes(
                config.relationship_type,
              )}
              value={config.expected_direction}
              onChange={(e) => update({ expected_direction: e.target.value })}
            >
              <option value="either">{ui("不限")}</option>
              <option value="positive">{ui("正向")}</option>
              <option value="negative">{ui("负向")}</option>
            </select>
          </label>
          <label>
            {ui("采样周期")}
            <select
              aria-label={ui("采样周期")}
              value={config.sampling_interval}
              onChange={(e) =>
                update({ sampling_interval: Number(e.target.value) })
              }
            >
              {[1, 5, 15, 60].map((n) => (
                <option key={n} value={n}>
                  {n} {ui("分钟")}
                </option>
              ))}
            </select>
          </label>
          {(
            [
              [
                "lookback_window",
                "回看样本",
                30,
                Math.min(1440, Math.floor(10080 / config.sampling_interval)),
                1,
              ],
              ["min_correlation", "最低相关强度", 0, 1, 0.01],
              ["max_residual_z", "偏离阈值 |Z|", 0.01, 20, 0.01],
              ...(config.relationship_type === "basket"
                ? [["weight_a", "标的 A 初始权重", 0.01, 0.99, 0.01]]
                : []),
            ] as [
              keyof Pick<
                Config,
                | "lookback_window"
                | "min_correlation"
                | "max_residual_z"
                | "weight_a"
              >,
              string,
              number,
              number,
              number,
            ][]
          ).map(([k, l, min, max, step]) => (
            <label key={k}>
              {ui(l)}
              <input
                required
                type="number"
                min={min}
                max={max}
                step={step}
                value={config[k]}
                onChange={(e) => update({ [k]: Number(e.target.value) })}
              />
            </label>
          ))}
          <label>
            {ui("启用")}
            <input
              type="checkbox"
              checked={config.enabled}
              onChange={(e) => update({ enabled: e.target.checked })}
            />
          </label>
          <button className="primary" disabled={busy}>
            {ui("保存关系")}
          </button>
          <button type="button" onClick={() => setEdit(null)}>
            {ui("取消")}
          </button>
          {!!edit.revision && (
            <button
              type="button"
              disabled={busy}
              onClick={() => write(edit, "DELETE")}
            >
              {ui("归档关系")}
            </button>
          )}
        </form>
      )}
      {msg && <p role="status">{ui(msg)}</p>}
    </section>
  );
}
