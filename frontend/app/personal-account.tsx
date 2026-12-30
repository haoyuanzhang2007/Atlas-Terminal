"use client";
import { ui } from "./language";
import { useState } from "react";
import { beijingDateTime } from "./time";
import { symbols } from "./instruments";

type Field = string | null;
export type Position = {
  posId: Field; instId: string; side: "long" | "short"; pos: string; avgPx: Field;
  markPx: Field; upl: Field; uplRatio: Field; ccy: Field; liqPx: Field; lever: Field;
  mgnMode: Field; bePx: Field; imr: Field; margin: Field; mgnRatio: Field;
  triggers?: {tpTriggerPx: Field; slTriggerPx: Field}[];
};
type Balance = { ccy: string; eq: Field; availBal: Field; frozenBal: Field };
export type AccountView = { state: string; asof: number | null; detail: string; account: null | {
  totalEq: string; positions: Position[]; balances: Balance[] } };

const value = (v: Field) => v || "—";
const states: Record<string,string> = { live:"实时同步", rest:"快照同步 · 实时通道连接中", stale:"数据待更新",
  unavailable:"暂不可用", unconfigured:"待配置" };
export const positionSide = (p: Position) => p.side === "long" ? "多仓" : "空仓";
export const positionKey = (p: Position) => p.posId || [p.instId,p.side,p.mgnMode].join("-");
const tone = (n: number) => n > 0 ? "pos" : n < 0 ? "neg" : "";
export const pnlTone = (p: Position) => tone(Number(p.upl));
function amount(v: Field, scale = 1, signed = false) {
  if (!v || !Number.isFinite(Number(v))) return "—";
  const n = Number(v) * scale;
  return n.toLocaleString("en-US", {minimumFractionDigits:2, maximumFractionDigits:2,
    signDisplay: signed ? "exceptZero" : "auto"});
}
export const positionPnl = (p: Position) => p.upl ? [amount(p.upl, 1, true), p.ccy].filter(Boolean).join(" ") : "—";
export function positionTriggers(p: Position) {
  return (p.triggers || []).flatMap(order => [
    {label:"止盈", price:order.tpTriggerPx}, {label:"止损", price:order.slTriggerPx}
  ]).filter((level): level is {label:string; price:string} => Number(level.price) > 0 && Number.isFinite(Number(level.price)));
}

export function PersonalAccount({symbol, balances, view, error, select}: {
  symbol: string; balances: boolean; view: AccountView | null; error: string; select: (symbol: string) => void;
}) {
  const [all, setAll] = useState(true);
  const data = view?.account;
  const positions = data?.positions.filter(p => all || p.instId === symbol) || [];
  return <div className="personal-account">
    {(error || view?.detail) && <p role="status">{ui(error || view?.detail || "")}</p>}
    <div className="personal-status"><strong>{error ? ui("数据待更新") : view ? ui(states[view.state]) : ui("正在读取")}</strong>
      {view?.asof && <small>{ui("最后同步")} {beijingDateTime(view.asof,true)} {ui("北京时间")}</small>}
      {!balances && <label><input type="checkbox" checked={!all} onChange={e=>setAll(!e.target.checked)}/> {ui("仅当前交易品种")}</label>}</div>
    {data && (balances ? <>
      <p>{ui("USDT 合约权益")}　<strong>{value(data.totalEq)} USDT</strong></p>
      <table><thead><tr>{["币种","权益","可用余额","挂单占用"].map(h=><th key={h}>{ui(h)}</th>)}</tr></thead>
      <tbody>{data.balances.map(b=><tr key={b.ccy}>{[b.ccy,b.eq,b.availBal,b.frozenBal].map((v,i)=><td key={i}>{value(v)}</td>)}</tr>)}</tbody></table>
      {!data.balances.length && <p>{ui("快照中无币种余额")}</p>}</> : <>
      <div className="positions-scroll"><table className="positions-table"><thead><tr>{["交易品种","持仓量（基础资产）","标记价格","开仓均价","预估强平价","盈亏平衡价","浮动盈亏","保证金率","保证金","止盈 / 止损"].map(h=><th key={h}>{ui(h)}</th>)}</tr></thead>
      <tbody>{positions.map(p=>{
        const name = p.instId + " 永续";
        const triggers = positionTriggers(p);
        const collateral = p.mgnMode === "isolated" ? p.margin : p.imr;
        return <tr key={positionKey(p)} className={'position-' + p.side}>
          <td>{symbols.includes(p.instId) ? <button onClick={()=>select(p.instId)}>{name}</button> : name}
            <small>{ui(positionSide(p))} · {p.lever ? ui(p.lever+"×") : "—"} · {p.mgnMode === "cross" ? ui("全仓") : p.mgnMode === "isolated" ? ui("逐仓") : value(p.mgnMode)}</small></td>
          <td className={p.side === "long" ? "pos" : "neg"}>{p.side === "short" ? "−" : "+"}{p.pos.replace(/^[-+]/,"")}</td>
          <td>{value(p.markPx)}</td><td>{value(p.avgPx)}</td><td>{value(p.liqPx)}</td><td>{value(p.bePx)}</td>
          <td className={pnlTone(p)}>{positionPnl(p)}{p.uplRatio && <small>{amount(p.uplRatio,100,true)}%</small>}</td>
          <td>{p.mgnRatio ? amount(p.mgnRatio,100)+"%" : "—"}</td>
          <td>{collateral ? amount(collateral)+" "+(p.ccy || "") : "—"}</td>
          <td>{triggers.length ? triggers.map((t,i)=><small key={i}>{ui(t.label)} {t.price}</small>) : "—"}</td>
        </tr>;
      })}</tbody></table></div>
      {!positions.length && <p>{view?.state === "stale" || error ? ui("上次快照无持仓") : ui("当前无持仓")} · {all ? ui("全部永续") : symbol}</p>}</>)}
  </div>;
}
