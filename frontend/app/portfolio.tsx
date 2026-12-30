"use client";

import { ui } from "./language";
import { useEffect, useState } from "react";
import { ArrowUpRight, BookOpen, ChevronDown, ChevronUp, CircleHelp, Eye, EyeOff, Landmark, LineChart, RefreshCw, WalletCards } from "lucide-react";
import { Discipline } from "./discipline";
import { PortfolioCurve, money, numeric, tone, type LedgerPoint } from "./portfolio-curve";
import { ManualLedger } from "./research";
import { ContractIcon } from "./contract-icon";
import { useFeed } from "./data";
import { Help } from "./help";
import { symbols } from "./instruments";
import { type AccountView, type Position, positionKey, positionTriggers } from "./personal-account";
import { beijingDateTime, labelTime } from "./time";
import type { Instrument } from "./types";
import "./portfolio.css";

type Flow = {
  days: number; state: "ready" | "empty" | "partial" | "loading" | "stale" | "unavailable";
  since: number | null; asof: number | null; detail: string; count: number;
  net: string | null; realized: string | null; fees: string | null; funding: string | null;
  transfer_in: string | null; transfer_out: string | null; points: LedgerPoint[];
};
type Account = NonNullable<AccountView["account"]>;
type Holding = Position & { notionalUsd?: string | null };
type Overview = AccountView & {upl_usdt: string | null; performance: Flow};
const status:Record<string,string>={live:"实时同步",rest:"快照同步",unconfigured:"未配置",stale:"快照已过期",unavailable:"暂不可用"};
const windows = [[1,"24 小时"],[7,"7 天"],[30,"30 天"],[90,"90 天"]] as const;
const precision = (v:unknown) => numeric(v)?.toLocaleString("en-US",{maximumFractionDigits:12}) ?? "—";
const portfolioPrivacy = "atlas.portfolio.hide";

function AccountBand({view,hidden}:{view:Overview|null;hidden:boolean}) {
  const book = view?.account;
  const rows:Holding[]|undefined = book?.positions;
  const counts = rows?.filter(p=>p.side==="long").length ?? 0;
  const value = rows?.every(p=>numeric(p.notionalUsd)!=null)
    ? rows.reduce((sum,p)=>sum+Math.abs(Number(p.notionalUsd)),0) : null;
  const leverage = (value!=null && Number(book?.totalEq)>0) ? value/Number(book?.totalEq) : null;
  const cash = book?.balances.find(b=>b.ccy==="USDT");
  const metrics=[
    {label:"USDT 合约权益",unit:"USDT",amount:book?.totalEq,caption:"含浮动盈亏",help:"币安合约账户 USDT 保证金余额，包含浮动盈亏。资金账户等其他账户不在此列。"},
    {label:"可用余额",unit:"USDT",amount:cash?.availBal,caption:ui("挂单占用 ")+money(cash?.frozenBal),help:"只读交易账户的 USDT 可用余额。与人工委托使用的账户可能不同。"},
    {label:"持仓名义价值",unit:"USDT",amount:value,caption:ui("总敞口 / 权益　")+(leverage==null?"—":money(leverage)+"×"),help:"将全部永续合约的 USDT 名义价值取绝对值后相加，多空不互抵。下方倍数为总名义价值除以总权益。"},
    {label:"浮动盈亏",unit:"USDT",amount:view?.upl_usdt,caption:rows?`${ui("全部永续 多")} ${counts} ${ui("· 空")} ${rows.length-counts}`:"当前仓位",signed:true,help:"仅汇总以 USDT 结算的永续合约浮盈浮亏，当前值不计入账单收益曲线。"}
  ];
  return <div className="pf-band" aria-label={ui("账户资金概况")}>{metrics.map(m=>
    <div key={m.label}>
      <Help term={m.label} context={m.help}>{ui(m.label)} <small>{ui(m.unit)}</small></Help>
      <strong className={!hidden&&m.signed?tone(m.amount):""}>{hidden?"••••••":money(m.amount,m.signed)}</strong>
      <small>{hidden?ui("已隐藏"):ui(m.caption)}</small>
    </div>)}</div>;
}

function Returns({flow,days,choose,hidden,error}:{flow?:Flow;days:number;choose:(n:number)=>void;hidden:boolean;error:string}) {
  const asof=flow?.asof, since=flow?.since;
  const summary = [
    ["已实现盈亏",flow?.realized],["交易手续费",flow?.fees],["资金费",flow?.funding],
    ["转入",flow?.transfer_in],["转出",flow?.transfer_out],
  ] as const;
  const hasData=flow?.net!=null&&flow.points.length>1;
  const stale=!!error||flow?.state==="stale";
  const partial=flow?.state==="partial" || !!(since && asof && asof-since < days*86400000);
  return <section className="pf-sheet pf-returns" aria-label={ui("收益曲线")}>
    <div className="pf-headline">
      <div><h2>{ui("累计净收益")} <Help term="累计净收益" context="在所选区间内，累计 USDT 永续的已实现盈亏、带符号的手续费与资金费。排除资金划转和当前浮动盈亏。转账栏只显示 USDT 交易账户划转。"><CircleHelp size={14}/></Help></h2>
        <strong className={hidden?"":tone(flow?.net)}>{hidden?"••••••":money(flow?.net,true)}</strong> <small>USDT</small>
      </div>
      <div className="pf-period" role="group" aria-label={ui("收益周期")}>
        {windows.map(([n,name])=><button type="button" key={n} aria-pressed={days===n} onClick={()=>choose(n)}>{ui(name)}</button>)}
      </div>
    </div>
    <div className="pf-range">
      {stale&&<b>{ui("数据待更新")}</b>}{partial&&<b>{ui("部分账单")}</b>}
      {since&&asof ? <>{beijingDateTime(since).slice(5)} — {beijingDateTime(asof).slice(5)} {ui("北京时间")}
        {!hidden&&<span> {ui("· USDT 永续 ·")} {flow.count} {ui("笔收益账单")}</span>}</> : <>{ui("Binance 永续账单 · 不含划转与浮盈")}</>}
    </div>
    {hasData && !hidden ? <PortfolioCurve points={flow.points}/> :
      <div className="pf-no-curve"><LineChart size={31} strokeWidth={1.45}/>
        <span>{hidden?ui("已隐藏账户金额"):ui(error || flow?.detail || "正在读取收益账单…")}</span>
      </div>}
    <div className="pf-details">{summary.map(([label,amount],i)=>
      <div key={label}><small>{ui(label)}</small><b className={hidden||i>2?"":tone(amount)}>{hidden?"••••":money(amount,i<3)}</b></div>
    )}</div>
  </section>;
}

function Positions({book,open,stale}:{book:Account;open:(s:string)=>void;stale:boolean}){
  const [expanded,setExpanded] = useState<string|null>(null);
  const rows:Holding[]=book.positions;
  if (!rows.length) return <div className="pf-blank"><WalletCards size={22}/>{stale?ui("上次快照无永续仓位"):ui("当前没有永续合约持仓")}</div>;
  return <div className="pf-positions">{rows.map(p=>{
    const known=symbols.includes(p.instId);
    const id=positionKey(p), show=expanded===id;
    const prices=positionTriggers(p);
    const margin=p.mgnMode==="isolated"?p.margin:p.imr;
    const direction=p.side==="long"?"多":"空";
    const title=p.instId;
    return <article key={id}>
      <div className="pf-position">
        <div className="pf-symbol"><ContractIcon symbol={p.instId}/>
          <div>{known?<button onClick={()=>open(p.instId)}>{title} <ArrowUpRight size={13}/></button>:<strong>{title}</strong>}
            <small><b className={p.side==="long"?"pos":"neg"}>{ui(direction)} {p.lever?ui(p.lever+"×"):"—"}</b> · {p.mgnMode==="cross"?ui("全仓"):p.mgnMode==="isolated"?ui("逐仓"):"—"}</small>
          </div>
        </div>
        <div><small>{ui("持仓量 /")} {ui(p.instId.replace(/USDT$/, ""))}</small><strong>{numeric(p.pos)==null?"—":ui(precision(Math.abs(Number(p.pos))))}</strong></div>
        <div><small>{ui("开仓均价")}</small><strong>{ui(precision(p.avgPx))}</strong></div>
        <div><small>{ui("标记价格")}</small><strong>{ui(precision(p.markPx))}</strong></div>
        <div><small>{ui("预估强平价")}</small><strong>{ui(precision(p.liqPx))}</strong></div>
        <div><small>{ui("浮盈 /")} {ui(p.ccy||"—")}</small><strong className={tone(p.upl)}>{money(p.upl,true)}</strong></div>
        <button className="pf-expand" aria-label={title+ui(" 仓位详情")} aria-expanded={show} onClick={()=>setExpanded(show?null:id)}>
          {show?<ChevronUp size={16}/>:<ChevronDown size={16}/>}
        </button>
      </div>
      {show&&<div className="pf-more">
        <div><small>{ui("收益率")}</small><span className={tone(p.uplRatio)}>{numeric(p.uplRatio)==null?"—":money(Number(p.uplRatio)*100,true)+"%"}</span></div>
        <div><small>{ui("名义价值 / USDT")}</small>{money(p.notionalUsd)}</div>
        <div><small>{ui("保证金 /")} {ui(p.ccy||"—")}</small>{money(margin)}</div>
        <div><small>{ui("盈亏平衡价")}</small>{ui(precision(p.bePx))}</div>
        <div><small>{ui("止盈 / 止损")}</small>{prices.length?prices.map((r,i)=><span key={i}>{ui(r.label)} {ui(precision(r.price))} </span>):ui("未返回保护价")}</div>
      </div>}
    </article>;
  })}</div>;
}

function Inventory({book,open,hidden,stale,error}:{book?:Account|null;open:(s:string)=>void;hidden:boolean;stale:boolean;error:string}){
  const [balances,setBalances]=useState(false);
  return <section className="pf-sheet pf-inventory" aria-label={ui("只读账户明细")}>
    <div className="pf-tabs">
      <button aria-pressed={!balances} onClick={()=>setBalances(false)}>{ui("当前仓位")}{book&&!hidden&&<small>{book.positions.length}</small>}</button>
      <button aria-pressed={balances} onClick={()=>setBalances(true)}>{ui("资产明细")}{book&&!hidden&&<small>{book.balances.length}</small>}</button>
      <small>{stale?ui("上次有效快照"):balances?ui("按原币种显示"):ui("全部永续合约")}</small>
    </div>
    {hidden || !book ? <div className="pf-blank">{hidden?ui("已隐藏账户明细"):ui(error || "正在读取账户…")}</div> :
      !balances ? <Positions book={book} open={open} stale={stale}/> :
      !book.balances.length ? <div className="pf-blank">{ui("快照中暂无币种余额")}</div> :
      <table><thead><tr>{["币种","权益","可用余额","挂单占用"].map(t=><th key={t}>{ui(t)}</th>)}</tr></thead>
        <tbody>{book.balances.map(row=><tr key={row.ccy}>
          <td>{ui(row.ccy)}</td><td>{ui(precision(row.eq))}</td><td>{ui(precision(row.availBal))}</td><td>{ui(precision(row.frozenBal))}</td>
        </tr>)}</tbody>
      </table>}
  </section>;
}

export default function Portfolio({open,instruments}:{open:(s:string)=>void;instruments:Instrument[]}) {
  const [days,setDays]=useState(30);
  const [hidden,setHidden]=useState(true);
  const [manual,setManual]=useState(false);
  const [retry,setRetry]=useState(0);
  const {value:view,error}=useFeed<Overview>(manual?null:`personal/portfolio?days=${days}&r=${retry}`,5000);
  const stale=!!error||view?.state==="stale";
  const state=error?"同步中断":view?status[view.state]||"未知状态":"同步中";
  useEffect(()=>{try{setHidden(localStorage.getItem(portfolioPrivacy)==="1")}catch{setHidden(false)}},[]);
  function toggle(){
    setHidden(!hidden);
    try{localStorage.setItem(portfolioPrivacy,hidden?"0":"1")}catch{}
  }
  return <div className="pf">
    <div className="pf-title">
      <h1>{ui("仓位与纪律")}</h1>
      {!manual&&<>
        <button aria-label={hidden?ui("显示账户金额"):ui("隐藏账户金额")} onClick={toggle}>{hidden?<EyeOff size={17}/>:<Eye size={17}/>}</button>
        <span data-live={!stale&&!!view?.account}><i/>{ui("Binance 只读账户 ·")} {ui(state)} {view?.asof&&labelTime(view.asof)}</span>
        <button aria-label={ui("重新读取账户")} onClick={()=>setRetry(i=>i+1)}><RefreshCw size={14}/></button>
      </>}
      <button className="pf-mode" onClick={()=>setManual(!manual)}>{manual?<Landmark size={15}/>:<BookOpen size={15}/>}{manual?ui("返回账户看板"):ui("手工记录")}</button>
    </div>
    {manual&&<div className="pf-manual">
      <p>{ui("独立手工账本 · 以下记录与测算不计入 Binance 收益，也不改变实际开仓纪律。")}</p>
      <ManualLedger instruments={instruments}/>
    </div>}
    <div hidden={manual}>
      {(error || view?.detail || stale)&&<p className="pf-warning" role="status">{ui(error||view?.detail||"账户数据暂未更新")}{stale&&view?.account?ui(" · 正在显示上次快照"):""}</p>}
      <AccountBand view={view} hidden={hidden}/>
      <div className="pf-main">
        <div className="pf-report">
          <Returns days={days} choose={setDays} flow={view?.performance} error={error} hidden={hidden}/>
          <Inventory book={view?.account} hidden={hidden} open={open} stale={stale} error={error||view?.detail||""}/>
        </div>
        <Discipline/>
      </div>
    </div>
  </div>;
}
