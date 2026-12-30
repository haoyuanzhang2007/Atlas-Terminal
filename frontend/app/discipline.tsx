"use client";

import { ui } from "./language";
import { useEffect, useState } from "react";
import { KeyRound, RefreshCw, ShieldCheck } from "lucide-react";
import "./discipline.css";

type Settings = {
  mode: "fixed" | "percent";
  enabled: boolean;
  capital: string;
  parts: number;
  percent: number;
  primary_leverage: number;
  other_leverage: number;
};
export type Policy = Settings & {
  version: number;
  live: boolean;
  active: boolean;
};
const example: Settings = {
  enabled: true, mode: "fixed", capital: "1000", parts: 3,
  percent: 1, primary_leverage: 1, other_leverage: 1,
};
const capitalFormat = /^\d{1,14}(\.\d{1,8})?$/;
const whole = (x: number, max: number) => Number.isInteger(x) && x >= 1 && x <= max;

// Match execution's round-down to 8 USDT decimals without binary floating-point rounding.
export function portion({capital, parts}: Pick<Settings, "capital" | "parts">) {
  if (!capitalFormat.test(capital) || !whole(parts, 1000)) return "";
  const [integer, fraction = ""] = capital.split(".");
  const units = BigInt(integer + fraction.padEnd(8, "0")) / BigInt(parts);
  if (!units) return "";
  const digits = units.toString().padStart(9, "0");
  return (digits.slice(0, -8) + "." + digits.slice(-8)).replace(/\.?0+$/, "");
}

export function dollars(value: string) {
  if (!/^\d+(\.\d+)?$/.test(value)) return "—";
  const [integer, decimal] = value.split(".");
  return BigInt(integer).toLocaleString("en-US") + (decimal ? "." + decimal : "");
}

function validate(s: Settings) {
  if (s.mode !== "fixed" && s.mode !== "percent") return "请选择开仓方式。";
  if (typeof s.capital !== "string" || !capitalFormat.test(s.capital) || Number(s.capital) <= 0)
    return "计划本金需大于零，最多 14 位整数和 8 位小数。";
  if (!whole(s.parts, 1000)) return "份数应为 1 到 1,000 的整数。";
  if (!portion(s)) return "单份预算至少为 0.00000001 USDT。";
  if (!Number.isFinite(s.percent) || s.percent < .01 || s.percent > 100)
    return "比例上限为 0.01% 到 100%。";
  if (!whole(s.primary_leverage, 125) || !whole(s.other_leverage, 125))
    return "杠杆上限应为 1 到 125 的整数。";
  return "";
}

function fields({mode, enabled, capital, parts, percent, primary_leverage, other_leverage}: Settings) {
  return {mode, enabled, capital, parts, percent, primary_leverage, other_leverage};
}

export const disciplineChannel = "atlas.discipline.change";
export async function disciplineRequest(body?: Settings & {version: number}, token = "", signal?: AbortSignal) {
  const deadline = AbortSignal.timeout(12000);
  const response = await fetch("/api/execution/discipline", {
    method: body ? "PUT" : "GET", credentials: "omit", redirect: "error", cache: "no-store",
    signal: signal ? AbortSignal.any([signal, deadline]) : deadline,
    ...(body ? {
      headers: {"Content-Type": "application/json", ...(token ? {Authorization: "Bearer " + token} : {})},
      body: JSON.stringify(body),
    } : {}),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 409) throw Error("纪律已变更，请刷新后重新核对。");
    throw Error(typeof data?.detail === "string" ? data.detail : "纪律服务不可用，请检查连接后刷新。");
  }
  if (!data || !Number.isSafeInteger(data.version) || data.version < 0 ||
      [data.live, data.active, data.enabled].some(x => typeof x !== "boolean") ||
      (data.active && !data.enabled) || validate(data)) throw Error("未收到完整纪律配置，请刷新核对。");
  return data as Policy;
}

export function Discipline() {
  const [saved, setSaved] = useState<Policy | null>(null);
  const [draft, setDraft] = useState<Settings>({...example, enabled: false});
  const [token, setToken] = useState("");
  const [reading, setReading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [reload, setReload] = useState(0);
  const busy = saving || reading;
  const fixed = draft.mode === "fixed";
  const budget = portion(draft);
  const invalid = validate(draft);
  const dirty = saved && JSON.stringify(fields(draft)) !== JSON.stringify(fields(saved));
  const needsBinding = saved?.enabled && !saved.active;
  const status = reading ? "读取中" : !saved ? "仅试算" : dirty ? "待保存" : !saved.enabled ? "已停用" :
    !saved.live ? "仅草稿" : saved.active ? "已生效" : "待授权";

  useEffect(() => {
    const controller = new AbortController();
    setReading(true);
    setToken("");
    setError("");
    setNote("");
    disciplineRequest(undefined, "", controller.signal).then(value => {
      if (controller.signal.aborted) return;
      setSaved(value);
      setDraft(fields(value));
    }).catch(() => {
      if (controller.signal.aborted) return;
      setSaved(null);
      setError("无法读取纪律。可在本页试算，恢复连接后请刷新。");
    }).finally(() => { if (!controller.signal.aborted) setReading(false); });
    return () => controller.abort();
  }, [reload]);

  function change(patch: Partial<Settings>) {
    setDraft(current => ({...current, ...patch}));
    setNote("");
    if (saved) setError("");
  }

  function changeMode(mode: Settings["mode"]) {
    if (mode === draft.mode) return;
    // An invalid hidden field must not prevent saving the newly selected mode.
    const fallback = saved || example;
    change({mode, ...(fixed && !budget ? {capital: fallback.capital, parts: fallback.parts} : {}),
      ...(!fixed && !(draft.percent >= .01 && draft.percent <= 100) ? {percent: fallback.percent} : {})});
  }

  async function save() {
    if (!saved || invalid || busy || (saved.live && !token)) return;
    setSaving(true);
    setNote("");
    setError("");
    try {
      const data = await disciplineRequest({...fields(draft), version: saved.version}, saved.live ? token : "");
      setSaved(data);
      setDraft(fields(data));
      setNote(!data.enabled ? "已停用。新委托按自选比例预览。" :
        !data.live ? "已保存草稿。启用实盘后须重新授权。" :
        data.active ? "已保存，下次预览将使用新纪律。" : "已保存，请核对交易授权。");
      try {
        const channel = new BroadcastChannel(disciplineChannel);
        channel.postMessage(data.version);
        channel.close();
      } catch { /* The execution service still enforces the version. */ }
    } catch (e) {
      setError(e instanceof Error && e.name === "Error" ? e.message :
        "保存结果未知，请刷新核对，避免重复保存。");
    } finally {
      setToken("");
      setSaving(false);
    }
  }

  function numeric(name: "parts" | "percent" | "primary_leverage" | "other_leverage",
                   title: string, unit: string, max: number) {
    return <label>{ui(title)}
      <span><input type="number" aria-label={ui(title)} value={Number.isFinite(draft[name]) ? draft[name] : ""}
        step={name === "percent" ? "any" : 1} min={name === "percent" ? .01 : 1} max={max}
        disabled={busy} onChange={e => change({[name]: e.target.valueAsNumber})}/>{ui(unit)}</span>
    </label>;
  }

  return <section className="discipline" aria-label={ui("开仓纪律")}>
    <div className="dc-head">
      <ShieldCheck size={18}/><h2>{ui("开仓纪律")}</h2>
      <small data-active={status === "已生效"}>{ui(status)}</small>
      <button type="button" aria-label={ui("刷新纪律")} title={ui("重新读取，放弃未保存的修改")}
        disabled={busy} onClick={() => setReload(n => n + 1)}><RefreshCw size={14}/></button>
    </div>
    <div className="dc-control">
      <button type="button" role="switch" aria-checked={draft.enabled} aria-label={ui("启用纪律")}
        disabled={busy} onClick={() => change({enabled: !draft.enabled})}>
        <span/>{ui("启用纪律")}
      </button>
      <button type="button" disabled={busy} title={ui("示例预算，不代表账户余额")}
        onClick={() => {change(example); setNote(!saved ? "示例仅用于试算。" : !saved.live ? "已载入示例，当前仅能保存草稿。" : "已载入示例，保存后才应用。");}}>{ui("载入示例")}</button>
    </div>
    <div className="dc-mode" role="group" aria-label={ui("开仓方式")}>
      <button type="button" aria-pressed={fixed} disabled={busy} onClick={() => changeMode("fixed")}>{ui("固定分份")}</button>
      <button type="button" aria-pressed={!fixed} disabled={busy} onClick={() => changeMode("percent")}>{ui("可用比例")}</button>
    </div>
    {fixed ? <div className="dc-fields dc-capital">
      <label>{ui("计划本金")}<span><input aria-label={ui("计划本金")} type="text" inputMode="decimal" maxLength={23}
        value={draft.capital} disabled={busy}
        onChange={e => change({capital: e.target.value.replace(/[,， ]/g, "")})}/>USDT</span></label>
      {numeric("parts", "均分份数", "份", 1000)}
    </div> : <div className="dc-fields">
      {numeric("percent", "单笔比例上限", "%", 100)}
      <p>{ui("按交易账户可用 USDT 计算，可在委托时调低。")}</p>
    </div>}
    <div className="dc-budget">
      <div><small>{fixed ? ui("每笔保证金预算") : ui("每笔最多使用")}</small>
        <strong>{fixed ? ui(dollars(budget)) : draft.percent > 0 && draft.percent <= 100 ? draft.percent : "—"}
          <small>{fixed ? "USDT" : "%"}</small>
        </strong>
      </div>
      <div className="dc-ruler" aria-hidden="true">
        <i style={{width: (fixed ? budget ? 100 / draft.parts : 0 : Math.min(100, Math.max(0, draft.percent))) + "%"}}/>
        {fixed && budget && draft.parts <= 48 && Array.from({length: draft.parts - 1}, (_, i) =>
          <span key={i} style={{left: ((i + 1) * 100 / draft.parts) + "%"}}/>)}
      </div>
      <p>{fixed ? ui("计划本金由你设定。单笔预算不随盈亏调整，额度不足时拒绝下单。") :
        ui("比例基于交易账户可用余额，与本页只读账户可能不同。")}</p>
    </div>
    <div className="dc-fields">
      {numeric("primary_leverage", "基准 杠杆上限", "×", 125)}
      {numeric("other_leverage", "其他合约上限", "×", 125)}
    </div>
    <p>{!draft.enabled ? ui("停用后按委托面板自选比例下单，仍受服务器限额约束。") :
      ui("仅影响新委托。交易账户与计划本金分开核算，服务器限额始终有效。")}</p>
    {saved?.live && <label>{ui("交易口令")}
      <span><KeyRound size={14}/><input type="password" autoComplete="new-password" aria-label={ui("纪律交易口令")}
        value={token} disabled={busy} placeholder={ui("仅用于本次保存")} onChange={e => setToken(e.target.value)}/></span>
    </label>}
    <div className="dc-actions">
      <button type="button" disabled={busy || !saved || !dirty}
        onClick={() => {if (saved) change(fields(saved));setToken("");}}>{ui("撤销修改")}</button>
      <button type="button" disabled={busy || !!invalid || !saved || (!dirty && !needsBinding) || (saved.live && !token)}
        onClick={save}>{saving ? ui("保存中…") : ui("保存纪律")}</button>
    </div>
    {(invalid || error) && <p role="alert">{ui(invalid || error)}</p>}
    {!reading && saved && !error && !invalid && <p role="status">{ui(note ||
      (dirty ? "有未保存的更改，保存后才应用。" : needsBinding ? "交易配置已变化，请凭口令重新保存。" :
      !saved.live ? "交易接口未启用，保存不会开启实盘。" : "保存纪律不会发出订单。"))}</p>}
  </section>;
}
