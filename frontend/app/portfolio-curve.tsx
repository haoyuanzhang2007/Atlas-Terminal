"use client";

import { ui, useLanguage } from "./language";
import { memo, useId, useMemo, useState } from "react";
import { beijingDateTime } from "./time";

export type LedgerPoint = {ts:number; net:string};
export function numeric(input: unknown) {
  if (typeof input !== "number" && (typeof input !== "string" || !input.trim())) return null;
  const n = Number(input);
  return Number.isFinite(n) ? n : null;
}
export function money(input:unknown, signed=false) {
  const n = numeric(input);
  if (n === null) return "—";
  const small = n !== 0 && Math.abs(n) < 0.01;
  if (small && Math.abs(n) < 0.00000001) return (n < 0 ? "−" : signed ? "+" : "") + "<0.00000001";
  return n.toLocaleString("en-US", { minimumFractionDigits:2,maximumFractionDigits:small ? 8 : 2,signDisplay:signed?"exceptZero":"auto" });
}
export function tone(input:unknown) {
  const n = numeric(input);
  return !n ? "" : n > 0 ? "pos" : "neg";
}

// Binance bills change the running total at discrete timestamps. Use a step, not
// interpolation between observations. Never extrapolate beyond the last bill view.
function build(points:LedgerPoint[]) {
  const first = points[0]?.ts, last = points.at(-1)?.ts;
  if (points.length < 2 || !last || !(last > first)) return null;
  const values = points.map(p => Number(p.net));
  if (points.some((p,i) => numeric(p.net) == null || !Number.isFinite(p.ts) || (i > 0 && p.ts < points[i-1].ts))) return null;
  const low = Math.min(0, ...values), high = Math.max(0, ...values);
  const span = high - low || 1;
  const quantum = 10 ** Math.floor(Math.log10(span / 4));
  const step = ( [1,2,2.5,5,10].find(v => v * quantum >= span / 4) || 10 ) * quantum;
  const lo = high===low ? -2*step : Math.floor(low/step)*step;
  const hi = high===low ? 2*step : Math.ceil(high/step)*step;
  const x = (t:number) => (t-first)/(last-first)*1000;
  const y = (n:number) => 208 - 195*(n-lo)/(hi-lo);
  const path = points.map((p,i) => i===0 ? `M0,${y(values[0])}` : `H${x(p.ts)}V${y(values[i])}`).join("");
  const ticks = Array.from({length:Math.round((hi-lo)/step)+1},(_,i) => Number((lo+i*step).toPrecision(9)));
  const axis = (n:number) => n.toLocaleString("en-US",{maximumFractionDigits:Math.max(0, Math.min(10,1-Math.floor(Math.log10(step)))),notation: Math.abs(n)>=1000000?"compact":"standard"});
  const dates = Array.from({length:6},(_,i)=> {
    const stamp=beijingDateTime(first+(last-first)*i/5);
    return last-first<=86400000 ? stamp.slice(11) : stamp.slice(5,10).replace("-", "/");
  });
  return {x,y,path,axis,ticks,dates,first,last};
}

export const PortfolioCurve = memo(function PortfolioCurve({points}:{points:LedgerPoint[]}) {
  useLanguage();
  const id=useId().replace(/[^a-zA-Z0-9_-]/g,"");
  const graph=useMemo(()=>build(points),[points]);
  const [hover,setHover]=useState<number|null>(null);
  if (!graph) return <div className="pf-no-curve">{ui("账单数据不足，暂时无法绘制收益曲线")}</div>;
  const {x,y,first,last,dates,path,axis,ticks}=graph;
  const index=hover==null ? points.length-1 : Math.max(0, Math.min(points.length-1,hover));
  const picked=points[index], level=Number(picked.net);
  const marker={left:x(picked.ts)/10+"%", top:y(level)/2.2+"%"};
  const baseline=y(0);
  const color=level<0?"var(--down)":level>0?"var(--up)":"var(--accent)";
  function find(ts:number){
    let lo=0, hi=points.length-1;
    while (lo<hi) {
      const mid = Math.ceil((lo+hi)/2);
      if (points[mid].ts<=ts) lo=mid;
      else hi=mid-1;
    }
    return lo;
  }
  return <div className="pf-curve">
    <div className="pf-plot" tabIndex={0} role="slider" aria-label={ui("累计净收益曲线，左右方向键查看账单")}
      aria-valuemin={0} aria-valuemax={points.length-1} aria-valuenow={index}
      aria-valuetext={beijingDateTime(picked.ts,true)+"，"+money(level,true)+" USDT"}
      onMouseMove={e=>{
        const r=e.currentTarget.getBoundingClientRect();
        const fraction=Math.max(0,Math.min(1,(e.clientX-r.left)/r.width));
        setHover(fraction>.997? points.length-1:find(first+(last-first)*fraction));
      }}
      onMouseLeave={()=>setHover(null)} onBlur={()=>setHover(null)}
      onFocus={()=>setHover(p=>p??points.length-1)}
      onKeyDown={e=>{
        if (!["ArrowRight","ArrowLeft","End","Home","Escape"].includes(e.key)) return;
        e.preventDefault();
        setHover(e.key==="Escape"? null : e.key==="Home"?0:e.key==="End"?points.length-1:
          Math.max(0,Math.min(points.length-1,index+(e.key==="ArrowLeft"?-1:1))));
      }}>
      {ticks.map(t=><div className={"pf-gridline"+(t===0?" zero":"")} key={t} style={{top:y(t)/2.2+"%"}}><span>{ui(axis(t))}</span></div>)}
      <svg width="100%" height="100%" preserveAspectRatio="none" viewBox="0 0 1000 220" aria-hidden="true">
        <defs>
          {["up","down"].map(kind=><linearGradient key={kind} id={id+kind} x1="0" x2="0" y1={kind==="up"?"0":"1"} y2={kind==="up"?"1":"0"}>
            <stop offset="0%" stopColor={`var(--${kind})`} stopOpacity=".2"/>
            <stop offset="100%" stopColor={`var(--${kind})`} stopOpacity=".02"/>
          </linearGradient>)}
          <clipPath id={id+"positive"}><rect width={1000} height={baseline}/></clipPath>
          <clipPath id={id+"negative"}><rect y={baseline} width={1000} height={220-baseline}/></clipPath>
        </defs>
        {["up","down"].map(kind=><g key={kind} clipPath={`url(#${id}${kind==="up"?"positive":"negative"})`}>
          <path d={path+`V${baseline}H0Z`} fill={`url(#${id}${kind})`}/>
          <path d={path} fill="none" stroke={`var(--${kind})`} strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
        </g>)}
      </svg>
      <div className="pf-marker" style={{...marker,background:color}}/>
      {hover!=null && <>
        <div className="pf-guide" style={{left:marker.left}}/>
        <div role="tooltip" className={"pf-tip "+(x(picked.ts)>550?"before":"after")} style={{left:marker.left}}>
          {beijingDateTime(picked.ts,true)}
          <b className={tone(level)}>{money(level,true)} USDT</b>
        </div>
      </>}
    </div>
    <div className="pf-time">{dates.map((d,i)=><span key={i}>{ui(d)}</span>)}</div>
  </div>;
});
