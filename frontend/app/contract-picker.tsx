"use client";

import { ui } from "./language";
import { useRef, useState, useEffect } from "react";
import { ChevronDown, Search, X } from "lucide-react";
import { base, delta, fmt, pct, priceDigits, type Instrument } from "./types";
import { desktopSymbol, groupOf, instrumentName, matchesContract, popular, symbols } from "./instruments";
import { savedFavorites } from "./favorite-sync";
import { ContractIcon } from "./contract-icon";

export function ContractPicker({symbol,instruments,select,quality}:{
  symbol:string;instruments:Instrument[];select:(s:string)=>void;quality:string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [query,setQuery]=useState(""),[group,setGroup]=useState("全部"),[index,setIndex]=useState(0);
  const [recent,setRecent]=useState<string[]>([]),[stars,setStars]=useState<string[]>([]);
  useEffect(()=>{
    try {
      const previous = JSON.parse(localStorage.getItem("atlas.recent")||"[]");
      const restored = (Array.isArray(previous) ? previous : []).map(desktopSymbol)
        .filter((s): s is string => s !== undefined);
      const history = [...new Set([symbol, ...restored])].slice(0,8);
      setRecent(history);localStorage.setItem("atlas.recent",JSON.stringify(history));
    } catch {}
  },[symbol]);
  const list=(group==="最近"?recent:group==="自选"?stars:group==="热门"?popular:symbols.filter(s=>group==="全部"||groupOf(s)===group))
    .filter(s=>matchesContract(s,query));
  const pick=(s:string)=>{dialog.current?.close();select(s)};
  useEffect(()=>{dialog.current?.querySelector('[data-highlight="true"]')?.scrollIntoView({block:"nearest"})},[index,query,group]);
  function show(){
    setStars(savedFavorites().filter(s => symbols.includes(s)));
    setQuery("");setGroup("全部");setIndex(0);dialog.current?.showModal();
    dialog.current?.querySelector("input")?.focus();
    if(dialog.current) dialog.current.querySelector(".picker-rows")!.scrollTop=0;
  }
  return <div className="contract-id">
    <button className="picker-toggle" aria-label={ui("选择合约")} aria-haspopup="dialog" onClick={show}>
      <ContractIcon symbol={symbol}/><span><b>{base(symbol)}/USDT</b><small>{ui("永续")}　{ui(quality)}</small></span><ChevronDown size={15}/>
    </button>
    <dialog ref={dialog} className="contract-picker" aria-label={ui("合约目录")} onClick={e=>{if(e.target===dialog.current)dialog.current.close()}}
      onKeyDown={e=>{
        if(e.nativeEvent.isComposing || !list.length)return;
        if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();setIndex((index+(e.key==="ArrowDown"?1:-1)+list.length)%list.length)}
        if(e.key==="Enter"&&e.target instanceof HTMLInputElement&&list[index]){e.preventDefault();pick(list[index])}
      }}>
      <div className="picker-head"><Search size={18}/><input aria-label={ui("查找合约")} placeholder={ui("搜索代码、名称或别名")} value={query}
        onChange={e=>{setQuery(e.target.value);setIndex(0)}}/><button aria-label={ui("关闭合约目录")} onClick={()=>dialog.current?.close()}><X size={17}/></button></div>
      <div className="picker-tabs">{["全部","热门","自选","最近",...new Set(symbols.map(groupOf))].map(g=><button key={g} aria-pressed={group===g}
        onClick={()=>{setGroup(g);setIndex(0);dialog.current?.querySelector("input")?.focus()}}>{ui(g)}</button>)}</div>
      <div className="picker-line"><span>{ui("永续合约")}</span><span>{ui("最新价")}</span><span>{ui("24h 涨跌")}</span></div>
      <div className="picker-rows">
        {list.map((s,j)=>{
          const item=instruments.find(i=>i.symbol===s), n=delta(item);
          return <button className="picker-line" key={s} aria-current={s===symbol} data-highlight={index===j} onClick={()=>pick(s)}>
            <span><ContractIcon symbol={s}/><b>{base(s)}</b><small>{ui(instrumentName(s))}</small></span>
            <span>{fmt(item?.channels.tickers?.last,priceDigits(item))}</span>
            <span className={n==null?"":n>=0?"pos":"neg"}>{pct(n)}</span>
          </button>
        })}
        {!list.length && <p>{group==="自选"?ui("在市场总览点星标添加自选"):ui("没有匹配的合约，可切至全部后搜索")}</p>}
      </div>
      <div className="picker-foot">{ui("↑ ↓ 选择 Enter 打开 Esc 关闭")}</div>
    </dialog>
  </div>
}
