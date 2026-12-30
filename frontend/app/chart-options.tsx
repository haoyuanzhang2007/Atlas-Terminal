"use client";
import { ui } from "./language";
import { useEffect, useState } from "react";
import { Bookmark, Check } from "lucide-react";
import { fmt } from "./types";
import "./chart-desk.css";
type Stroke = {color:string;width:1|2|3;pattern:"solid"|"dash"|"dot";hidden:boolean};
export type StudyOptions = {
  ma?: boolean;
  maPeriods?: number[];
  volume?: boolean;
  volumeOpacity?: number;
  styles?: Record<string,Stroke>;
  overlay: string;
  oscillator: string;
  period: number;
  markers: boolean;
  signals?: boolean;
  moreOverlays?: string[];
  moreOscillators?: string[];
};
export type ChartMarker =
  | {kind: "event"; ts: number; id: string; label: string; source: string; author?: string; url?: string;
     score?: number; assessment?: string; impact?: {direction: string; reason: string};
     received?: number; scheduled?: number; pending?: boolean; basis?: string}
  | {kind: "signal"; ts: number; id: string; label: string; detail: string; severity: string;
     lifecycle: string; invalidation_price?: number; direction?: string | null};

export type Coverage = {start:number;end:number;events:boolean;posts:boolean;signals:boolean};
export type StudyData = {
  points: ({ ts: number } & Record<string, number | null>)[];
  markers: ChartMarker[];
  coverage?: Coverage;
};
export const defaultStudy: StudyOptions = {
  overlay: "",
  oscillator: "",
  period: 20,
  markers: true, signals: false,
};
type Study = {
  key: string;
  name: string;
  description: string;
  fields: [string, string][];
  levels?: number[];
  custom?: boolean;
  price?: boolean;
};

const overlays: Study[] = [
  {key:"sar", name:"SAR", description:"抛物线转向点。初始加速 0.02，每次创新极值递增 0.02，上限 0.2。震荡时反向点可能频繁出现。",fields:[["sar","转向"]]},
  {"key": "ma_stack", "name": "EMA 组合", "description": "5、10、20 根指数均线。观察短中期斜率与交叉。", "fields": [["ema5", "5"], ["ema10", "10"], ["ema20", "20"]]},
  {"key": "bbi", "name": "BBI", "description": "3、6、12、24 根简单均线的平均值。", "fields": [["bbi", "多空"]]},
  {"key": "envelope", "name": "ENV", "description": "20 根均线上下各 2.5% 的固定比例包络线。", "fields": [["env_high", "上"], ["env_low", "下"]]},
  { key: "custom_ema", name: "EMA", custom: true,
    description: "指数移动平均。近期收盘价权重更高，用斜率观察趋势变化。周期越短，对波动越敏感。",
    fields: [["custom_ema", "均线"]] },
  { key: "custom_sma", name: "SMA", custom: true,
    description: "简单移动平均。对最近 N 根收盘价等权求均值，可观察当前价格偏离平均水平的程度。",
    fields: [["custom_sma", "均线"]] },
  { key: "custom_wma", name: "WMA", custom: true,
    description: "线性加权移动平均。最早一根权重 1，最新一根权重 N。与同周期 SMA 比较近期价格变化。",
    fields: [["custom_wma", "均线"]] },
  { key: "vwap20", name: "VWAP 20",
    description: "滚动成交量加权均价。按成交量加权最近 20 根的高、低、收均值，比较现价与成交重心。",
    fields: [["vwap20", "均价"]] },
  { key: "boll", name: "布林带",
    description: "中轨为 20 根收盘均线，上下轨相距中轨 2 倍标准差。带宽扩大表明近期波动加大。",
    fields: [["boll_upper", "上"], ["sma20", "中"], ["boll_lower", "下"]] },
  { key: "donchian", name: "唐奇安", custom: true,
    description: "上轨取近 N 根最高价，下轨取最低价。对照上一根的通道边界，查看价格是否突破原区间。",
    fields: [["dc_high", "上"], ["dc_low", "下"]] },
  { key: "keltner", name: "肯特纳",
    description: "中轨为 EMA 20，上下各加减 2 倍 ATR 14。根据波幅调整通道宽度，比较价格与区间边界。",
    fields: [["kc_high", "上"], ["ema20", "中"], ["kc_low", "下"]] },
];
const oscillators: Study[] = [
  {key:"vol", name:"VOL", description:"每根收盘成交量，以及 5 根和 10 根均量。",fields:[["volume","基础资产"],["vol_ma5","MA5"],["vol_ma10","MA10"]]},
  {key:"stoch_rsi", name:"StochRSI", description:"RSI 14 在最近 14 个 RSI 值中的位置，缩放到 0 到 100。",levels:[20,80],fields:[["stoch_rsi","强弱"]]},
  {"key": "kdj", "name": "KDJ", "description": "9 根位置的平滑 K、D 和放大差异的 J。", "fields": [["kdj_k", "K"], ["kdj_d", "D"], ["kdj_j", "J"]], "levels": [20, 80]},
  {"key": "wr", "name": "W%R", "description": "收盘价距近 14 根最高价占高低区间的负百分比。", "fields": [["wr", "位置"]], "levels": [-80, -20]},
  {"key": "mfi", "name": "MFI", "description": "按典型价格与成交量衡量 14 根资金流强弱。", "fields": [["mfi", "强弱"]], "levels": [20, 80]},
  {"key": "dmi", "name": "DMI", "description": "Wilder 14 根方向运动指数与 ADX 趋势强度。", "fields": [["di_plus", "+DI"], ["di_minus", "-DI"], ["adx14", "ADX"]]},
  {"key": "mom", "name": "MTM", "description": "与 14 根前收盘价之差。", "fields": [["mom", "动量"]], "price": true},
  {"key": "obv", "name": "OBV", "description": "按收盘涨跌累计成交量，从连续样本起点开始。", "fields": [["obv", "能量潮"]]},
  {"key": "adl", "name": "A/D", "description": "根据收盘在振幅中的位置加权累积成交量，从样本起点开始。", "fields": [["adl", "累积"]]},
  {"key": "bias", "name": "BIAS", "description": "收盘相对 20 根均线的乖离百分比。", "fields": [["bias", "乖离"]]},
  {"key": "bbw", "name": "BBW", "description": "布林带宽度相对中轨百分比。", "fields": [["bbw", "带宽"]]},
  {"key": "percent_b", "name": "%B", "description": "收盘在布林带内的位置，0 是下轨，1 是上轨。", "fields": [["percent_b", "百分比"]]},
  { key: "rsi14", name: "RSI 14", levels: [30, 70],
    description: "相对强弱指数。用 14 根平滑涨跌幅衡量动量，30 和 70 是常用观察线，强趋势中可持续越线。",
    fields: [["rsi14", "强弱"]] },
  { key: "macd", name: "MACD", levels: [0], price: true,
    description: "DIF 为 EMA 12 减 EMA 26，信号线 DEA 为 DIF 的 EMA 9。柱高为 DIF 减 DEA，观察动量扩大或收敛。",
    fields: [["macd", "DIF"], ["macd_signal", "DEA"], ["macd_hist", "柱"]] },
  { key: "atr14", name: "ATR 14", price: true,
    description: "平均真实波幅。用 14 根平滑每根高低价及前收构成的范围，单位 USDT。反映波动大小，不提供方向。",
    fields: [["atr14", "波幅"]] },
  { key: "adx14", name: "ADX 14", levels: [25],
    description: "平均趋向指数。对 14 根的正负方向运动差异做平滑，数值上升表示趋势增强，须结合价格判断方向。",
    fields: [["adx14", "强度"]] },
  { key: "stoch", name: "随机指标", levels: [20, 80],
    description: "快速随机指标。%K 为收盘在近 14 根高低区间内的百分位位置，%D 为 %K 的 3 根均线。比较两线动量。",
    fields: [["stoch_k", "%K"], ["stoch_d", "%D"]] },
  { key: "cci20", name: "CCI 20", levels: [-100, 100],
    description: "顺势指标。衡量典型价格偏离 20 根均值的幅度，以平均绝对偏差的 0.015 倍为单位。参考线为 ±100。",
    fields: [["cci20", "偏离"]] },
  { key: "rvol20", name: "相对量", levels: [1],
    description: "相对成交量。该根成交量除以前 20 根平均数量。1 倍表示与均值相同，可配合价格观察放量。",
    fields: [["rvol20", "倍数"]] },
  { key: "roc", name: "ROC", levels: [0], custom: true,
    description: "变动率。当前收盘相对 N 根前收盘的涨跌百分比。过零代表与观察起点相比的方向发生变化。",
    fields: [["roc", "涨跌 %"]] },
];
const studyName = (s: Study, period: number) => ui(s.name) + (s.custom ? " " + period : "");
const hint = (s: Study, period: number) => ui(s.description).replace(/\bN\b/g, String(period));
function keys(o: StudyOptions, id: "overlay"|"oscillator") {
  const rest = id==="overlay" ? o.moreOverlays : o.moreOscillators;
  return [...new Set([o[id], ...(Array.isArray(rest) ? rest : [])].filter(Boolean))].slice(0,6);
}
export function selectedStudies(o: StudyOptions) {
  const selected = (id: "overlay"|"oscillator", items: Study[]) =>
    keys(o,id).flatMap(key=>items.filter(i=>i.key===key));
  return [
    ...selected("overlay",overlays).map((study,i)=>({study,pane:0,offset:i})),
    ...selected("oscillator",oscillators).map((study,i)=>({study,pane:i+1,offset:0})),
  ];
}
export function visibleMarkers(markers: ChartMarker[], study: StudyOptions) {
  return markers.filter(m => m.kind==="event" ? study.markers : study.signals);
}
export function studyColor(pane: number, index: number, light: boolean) {
  const palette = pane === 0
    ? light ? ["#265bcf", "#b96900", "#0d8396"] : ["#80acff", "#ffbd66", "#49d1db"]
    : light ? ["#7451c5", "#bb6906"] : ["#bb9aff", "#ffc574"];
  return [...palette, "#c3549e", "#719732", "#b55b54", "#8c6ad4", "#35819b"][index % (palette.length+5)];
}

export const averagePeriods = (o: StudyOptions) => o.maPeriods ?? [5, 10, 20];
export const maPalette = (light: boolean) => light
  ? ["#ad630b", "#b23882", "#07808c"] : ["#ecb356", "#e677b1", "#54c3d6"];

export function stroke(opts:StudyOptions,id:string,color:string,width:1|2=1): Stroke {
  const style=opts.styles?.[id];
  return style && /^#[a-fA-F0-9]{6}$/.test(style.color) && [1,2,3].includes(style.width) &&
    ["solid","dash","dot"].includes(style.pattern)
    ? style : {color,width,pattern:"solid",hidden:false};
}

function ChartDesign({opts,light,update}:{
  opts:StudyOptions;light:boolean;update:(patch:Partial<StudyOptions>)=>void;
}) {
  const [selection,pick]=useState("ma0");
  const periods=averagePeriods(opts);
  const lines=[
    ...maPalette(light).map((color,i)=>({id:"ma"+i,name:"MA "+periods[i],color,width:1 as const})),
    ...selectedStudies(opts).flatMap(({study:s,pane,offset})=>
      s.fields.flatMap(([key,label],i)=>key==="macd_hist" ? [] : [{
        name:studyName(s,opts.period)+(s.fields.length>1?" · "+ui(label):""),
        id:s.key+"_"+key, color:studyColor(pane, i+offset, light), width:pane && !i ? 2 as const : 1 as const
      }]))
  ];
  const row=lines.find(curve=>curve.id===selection) || lines[0];
  const style=stroke(opts,row.id,row.color,row.width);
  const bars=row.id==="vol_volume",dots=row.id==="sar_sar";
  return <details className="chart-design">
    <summary>{ui("均线、成交量与线条样式")}</summary>
    <form onSubmit={e=>{
      e.preventDefault();
      const input=new FormData(e.currentTarget);
      update({ma:input.has("ma"),volume:input.has("volume"),
        volumeOpacity:Number(input.get("alpha")),
        maPeriods:periods.map((_,i)=>Number(input.get("period"+i)))});
    }}>
      <label><input name="ma" type="checkbox" defaultChecked={opts.ma!==false} key={"ma"+opts.ma}/>MA</label>
      {periods.map((n,i)=><input type="number" key={i+"/"+n} name={"period"+i} required min={2} max={100}
          aria-label={ui("MA 线 ")+(i+1)+ui(" 周期")} defaultValue={n}/>)}
      <label><input name="volume" type="checkbox" defaultChecked={opts.volume!==false} key={"vol"+opts.volume}/>
        {ui("主图成交量")}</label>
      <label>{ui("不透明度")}<input name="alpha" type="number" min={10} max={100} required
        defaultValue={opts.volumeOpacity??50} key={opts.volumeOpacity}/>%</label>
      <button type="submit">{ui("应用参数")}</button>
    </form>
    <form key={row.id+JSON.stringify(style)} onSubmit={e=>{
      e.preventDefault();
      const input=new FormData(e.currentTarget);
      const next:Stroke={color:String(input.get("color")),width:Number(input.get("width") || 1) as Stroke["width"],
        pattern:String(input.get("pattern") || "solid") as Stroke["pattern"],hidden:input.has("hidden")};
      update({styles:{...opts.styles,[row.id]:next}});
    }}>
      <select aria-label={ui("编辑图线")} value={row.id} onChange={e=>pick(e.target.value)}>
        {lines.map(c=><option key={c.id} value={c.id}>{ui(c.name)}{opts.styles?.[c.id]?.hidden?ui(" · 隐藏"):""}</option>)}
      </select>
      <input type="color" name="color" aria-label={ui("图线颜色")} defaultValue={style.color}/>
      {!bars && <select aria-label={dots?ui("圆点大小"):ui("线宽")} name="width" defaultValue={style.width}>
        {[1,2,3].map(n=><option key={n} value={n}>{n} px</option>)}
      </select>}
      {!dots && !bars && <select aria-label={ui("线型")} name="pattern" defaultValue={style.pattern}>
        <option value="solid">{ui("实线")}</option><option value="dash">{ui("虚线")}</option><option value="dot">{ui("点线")}</option>
      </select>}
      <label><input name="hidden" type="checkbox" defaultChecked={style.hidden}/>{ui("隐藏")}</label>
      <button type="submit">{ui("应用样式")}</button>
      <button type="button" onClick={()=>{
        const styles={...opts.styles};
        delete styles[row.id];
        update({styles});
      }}>{ui("还原此线")}</button>
    </form>
  </details>;
}

export function StudyReadout({ opts, point, digits, light, previous }: {
  previous: boolean; opts: StudyOptions; point?: StudyData["points"][number]; digits: number; light: boolean;
}) {
  if (!opts.overlay && !opts.oscillator) return null;
  return <div className="cd-values" aria-label={ui("光标所在 K 线的收盘指标")}>
    {selectedStudies(opts).map(({study, pane,offset}) => study && (
      <span key={study.key} title={ui(hint(study, opts.period))} tabIndex={0}>
        <small>{pane ? ui("副") : ui("主")}</small>
        <strong>{ui(studyName(study, opts.period))}</strong>
        {study.fields.map(([key, label], index) => {
          const v = point?.[key];
          const style=stroke(opts,study.key+"_"+key,studyColor(pane,index+offset,light));
          if(style.hidden) return <span key={key}>{ui(label)}{ui("已隐藏")}</span>;
          const color = key === "macd_hist" && v != null
            ? (v >= 0 ? "var(--up)" : "var(--down)") : style.color;
          return <span style={{color}} key={key}>
            {study.fields.length > 1 && ui(label + " ")}{fmt(v, !pane || study.price ? digits : 2)}
          </span>;
        })}
      </span>
    ))}
    <small>{!point ? ui("无可用收盘值") : previous ? ui("上根收盘") : ui("仅收盘值")}</small>
  </div>;
}

export function useChartOptions() {
  const [opts, setOpts] = useState(defaultStudy);
  useEffect(() => {
    try {
      const o = JSON.parse(localStorage.getItem("atlas.indicator-template") || "null");
      if (o && (o.overlay === "" || overlays.some(s => s.key === o.overlay)) &&
        (o.oscillator === "" || oscillators.some(s => s.key === o.oscillator)) &&
        Number.isInteger(o.period) && o.period >= 2 && o.period <= 100)
        setOpts({ overlay: o.overlay, oscillator: o.oscillator, period: o.period, markers: o.markers === true,
          ma:o.ma!==false, volume:o.volume!==false,
          maPeriods:Array.isArray(o.maPeriods) && o.maPeriods.length===3 &&
            o.maPeriods.every((n:unknown)=>typeof n==="number" && Number.isInteger(n) && n>=2 && n<=100) ? o.maPeriods : undefined,
          volumeOpacity:Number.isInteger(o.volumeOpacity) && o.volumeOpacity>=10 && o.volumeOpacity<=100 ? o.volumeOpacity : 50,
          styles:o.styles && typeof o.styles==="object" && !Array.isArray(o.styles) ? o.styles: {},
          signals: o.signals===true, moreOverlays: keys(o,"overlay").slice(1), moreOscillators: keys(o,"oscillator").slice(1) });
    } catch {}
  }, []);
  return [opts, setOpts] as const;
}

export function StudyControls({opts, change,light}: {
  light:boolean;
  opts: StudyOptions; change: (o: StudyOptions) => void;
}) {
  const [message, setMessage] = useState("");
  const [tip, setTip] = useState("");
  const update = (s: Partial<StudyOptions>) => {
    change({ ...opts, ...s });
    setMessage("");
  };
  const save = () => {
    try {
      localStorage.setItem("atlas.indicator-template", JSON.stringify(opts));
      setMessage("模板已保存");
    } catch {
      setMessage("存储不可用");
    }
  };
  const groups = [
    { id: "overlay", title: "主图", items: overlays },
    { id: "oscillator", title: "副图", items: oscillators },
  ] as const;
  function toggle(id:"overlay"|"oscillator", key:string) {
    const current = keys(opts,id);
    const next = !key ? [] : current.includes(key) ? current.filter(k=>k!==key) : [...current,key];
    if (next.length>6) {setMessage("每组最多 6 项");return;}
    update({[id]:next[0]||"", [id==="overlay"?"moreOverlays":"moreOscillators"]:next.slice(1)});
  }
  const note = (text: string) => ({
    onMouseEnter: () => setTip(text), onFocus: () => setTip(text),
    onMouseLeave: () => setTip(""), onBlur: () => setTip(""),
    "aria-describedby": "cd-study-tip",
  });
  return (
    <section className="cd-studies" aria-label={ui("指标设置")}>
      {groups.map(({ id, title, items }) => (
        <div role="group" aria-label={ui(title)} key={id}>
          <strong>{ui(title)} {keys(opts,id).length}/6</strong>
          <button type="button" aria-pressed={!opts[id]} onClick={() => toggle(id,"")}
            {...note(ui("关闭") + " " + ui(title) + " " + ui("指标，保留已保存的模板。"))}>{ui("关闭")}</button>
          {items.map(s => <button key={s.key} type="button" aria-pressed={keys(opts,id).includes(s.key)}
            onClick={() => toggle(id,s.key)}
            {...note(hint(s, opts.period))}>{ui(studyName(s, opts.period))}</button>)}
        </div>
      ))}
      <div>
        <label {...note("以当前 K 线的根数为单位，影响 EMA、SMA、WMA、唐奇安和 ROC。输入 2 到 100 后按回车生效。")}>
          {ui("周期")}
          <input aria-label={ui("周期")} type="number" min={2} max={100} step={1}
            defaultValue={opts.period} key={opts.period}
            onKeyDown={e => {if (e.key === "Enter") e.currentTarget.blur();}}
            onBlur={e => {
              const n = Number(e.currentTarget.value);
              if (n >= 2 && n <= 100 && Number.isInteger(n)) {
                if (n !== opts.period) update({ period: n });
              } else {
                e.currentTarget.value = String(opts.period);
                setMessage("周期限 2–100 整数");
              }
            }}/>
        </label>
        <button type="button" onClick={save} {...note("在本机保存主副图、周期与标记设置，重新打开终端时恢复。")}>
          {message === "模板已保存" ? <Check size={14}/> : <Bookmark size={14}/>}
          {ui(message || "保存指标模板")}
        </button>
      </div>
      <ChartDesign opts={opts} light={light} update={update}/>
      <p id="cd-study-tip" role="tooltip">{ui(tip || "悬停或用 Tab 聚焦指标查看含义。已收盘的连续 K 线用于计算，数据不足时显示 —。")}</p>
    </section>
  );
}
