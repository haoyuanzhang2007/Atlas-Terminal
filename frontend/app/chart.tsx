"use client";
import { ui, useLanguage } from "./language";
import { beijingDateTime, labelTime, wireDuration } from "./time";
import { ContextStrip, markerKey, publicationTime, useChartWindow } from "./chart-context";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  createChart,
  ColorType,
  CrosshairMode,
  TickMarkType,
  createSeriesMarkers,
  CandlestickSeries,
  HistogramSeries,
  LineSeries,
  LineStyle,
  type IPriceLine,
  type SeriesMarker,
  type UTCTimestamp,
  type Time,
} from "lightweight-charts";
import { maPalette, averagePeriods, stroke, visibleMarkers, selectedStudies, studyColor, StudyReadout, type ChartMarker, type StudyData, type StudyOptions } from "./chart-options";
import { ChartTools } from "./chart-tools";
import TimingGuide from "./timing-guide";
import type { Protection, Tool } from "./chart-marks";
import { type Position, positionKey, positionPnl, pnlTone, positionSide, positionTriggers } from "./personal-account";
import { PriceAlerts, type AlertPlot } from "./price-alerts";
import { readingNotes, annotationLabel, overlay, type Annotation, type ChartPlan } from "./ai-overlay";
import { recordChartUpdate } from "./browser-metrics";
import { type Bar, fmt, frameMinutes } from "./types";
import { ClosedStudies, type StudyPoint } from "./closed-studies";

function sameBar(a: Bar, b: Bar) {
  return (
    a === b ||
    (a.ts === b.ts &&
      a.o === b.o &&
      a.h === b.h &&
      a.l === b.l &&
      a.c === b.c &&
      a.vol === b.vol &&
      a.closed === b.closed)
  );
}
const candlePoint = (r: Bar) => ({
  time: (r.ts / 1000) as UTCTimestamp,
  open: r.o,
  high: r.h,
  low: r.l,
  close: r.c,
});
const studyPoint = (p:StudyPoint,key:string) => {
  const time = (p.ts / 1000) as UTCTimestamp;
  const value = p[key];
  if(value==null)return {time};
  return key==="macd_hist"
    ? {time,value,color:value>=0?"#169e8eb0":"#e05f69b0"}
    : {time,value};
};
const dash=(pattern:string)=>pattern==="dot" ? LineStyle.Dotted : pattern==="dash" ? LineStyle.Dashed : LineStyle.Solid;

// The MA shortcut obeys the same closed-bar / contiguous-window rules as studies.
function movingAverage(rows: Bar[], index: number, n: number, span: number) {
  if (index < n - 1) return null;
  let sum = 0;
  for (let i = index; i > index - n; i--) {
    const row = rows[i];
    if (!row.closed || row.ts !== rows[index].ts - (index - i) * span) return null;
    sum += row.c;
  }
  return sum / n;
}

type MarkerTone = "up" | "down" | "flat" | "unknown" | "anchor" | "event" | "post";

function markerSign(marker: ChartMarker): [MarkerTone, string] {
  if (marker.kind === "event") {
    switch (marker.impact?.direction) {
      case "利好": return ["up", ui("事件偏涨")];
      case "利空": return ["down", ui("事件偏跌")];
      case "中性": return ["flat", ui("事件中性")];
      default: return ["unknown", ui("事件未明")];
    }
  }
  switch (marker.direction) {
    case "long_candidate": return ["up", ui("信号看涨")];
    case "short_candidate": return ["down", ui("信号看跌")];
    case "bar_up": return ["up", ui("放量涨")];
    case "bar_down": return ["down", ui("放量跌")];
    case "bar_flat": return ["flat", ui("放量平")];
    default: return ["unknown", ui("信号未明")];
  }
}

function MarkerDetail({ records, symbol, digits, close }: {
  records: ChartMarker[]; symbol: string; digits: number; close: () => void;
}) {
  const [choice, setChoice] = useState("");
  const [kind, setKind] = useState(records[0].kind);
  const active = records.some(m=>m.kind===kind) ? kind : records[0].kind;
  const group = records.filter(m=>m.kind===active);
  const selected = group.find(m => markerKey(m) === choice) || group[0];
  const label = (m: ChartMarker) => m.kind === "signal" ? ui("信号") : ui("事件");
  const stages: Record<string, string> = {
    watching: "观察中", confirmed: "已确认", expired: "已过期", invalidated: "已失效", acknowledged: "已读",
  };
  return (
    <aside className="marker-detail" aria-label={ui("图表标记详情")}>
      <header><b>{ui(label(selected))}{ui("详情")}</b><button type="button" onClick={close} aria-label={ui("关闭标记详情")}>×</button></header>
      {records.length>group.length && <div className="desk-tabs">
        {(["event","signal"] as const).map(k=><button key={k} type="button" aria-pressed={active===k}
          onClick={()=>setKind(k)}>{k==="event"?ui("事件"):ui("技术信号")} {records.filter(m=>m.kind===k).length}</button>)}
      </div>}
      {group.length > 1 && (
        <label>{ui("本根 K 线有")} {group.length} {ui("条")}{ui(label(selected))}
          <select value={markerKey(selected)} aria-label={ui("选择")+ui(label(selected))} onChange={e => setChoice(e.target.value)}>
            {group.map(m => <option key={markerKey(m)} value={markerKey(m)}>{ui(label(m))} · {ui(m.label)}</option>)}
          </select>
        </label>
      )}
      <small>{beijingDateTime(publicationTime(selected), true)} {ui("北京时间")}</small>
      {selected.kind === "event" ? <>
        <strong>{ui(selected.label)}</strong>
        <small>{[selected.source, selected.author].filter(Boolean).join(" · ")}{selected.score != null ? (ui(" · AI 重要度 ") + (selected.score) + "/5") : selected.pending ? ui(" · 等待研判") : ""}</small>
        {!!selected.scheduled ? <small>{ui("按日程时间定位")}</small> : !!selected.received && selected.received>=selected.ts &&
          <small>{ui("终端收到于")} {beijingDateTime(selected.received,true).slice(5)} {ui("· 距发布")} {ui(wireDuration(selected.received-publicationTime(selected)))}</small>}
        {selected.basis && <p className="cx-basis"><b>{symbol.replace(/USDT$/, "")} {ui("关联")}</b>　{selected.basis}</p>}
        {selected.assessment && <p>{ui(selected.assessment)}</p>}
        {selected.impact && <p><b>{symbol.replace(/USDT$/, "")} {ui("影响 ·")} {ui(selected.impact.direction)}</b>　{selected.impact.reason}</p>}
        {selected.source!=="市场异动" && <a className="cx-context" href={"/events/?story="+encodeURIComponent(selected.source+"/"+selected.id)} target="_blank" rel="noreferrer">{ui("在信息中心看全文 ↗")}</a>}
        {selected.url && /^https?:\/\//i.test(selected.url) && <a href={selected.url} target="_blank" rel="noreferrer">{ui("阅读原文 ↗")}</a>}
      </> : <>
        <strong>{ui(selected.detail || selected.label)}</strong>
        <small>{ui(markerSign(selected)[1])} · {ui(selected.severity)} · {ui(stages[selected.lifecycle] || selected.lifecycle)}</small>
        <p>{ui("触发规则")}　{ui(selected.label)}</p>
        {selected.invalidation_price != null && <p>{ui("失效价")}　{fmt(selected.invalidation_price, digits)} USDT</p>}
      </>}
    </aside>
  );
}

type HistoryControl = {
  earlier: () => void;
  state: "ready" | "loading" | "end" | "error";
};

// Both sources are chronological. At equal timestamps the incoming observation wins.
function mergeBars(existing: Bar[], incoming: Bar[]) {
  if (!incoming.length) return existing;
  let first = 0, hi = existing.length;
  while (first < hi) {
    const mid = (first + hi) >>> 1;
    if (existing[mid].ts < incoming[0].ts) first = mid + 1;
    else hi = mid;
  }
  if (first === existing.length) return existing.concat(incoming);
  if (existing.length === first + incoming.length &&
      incoming.every((r, i) => sameBar(r, existing[first + i]))) return existing;
  const merged = existing.slice(0, first);
  let i = first, j = 0;
  while (i < existing.length && j < incoming.length) {
    if (existing[i].ts < incoming[j].ts) merged.push(existing[i++]);
    else {
      if (existing[i].ts === incoming[j].ts) i++;
      merged.push(incoming[j++]);
    }
  }
  return merged.concat(existing.slice(i), incoming.slice(j));
}

const emptyPoints: StudyPoint[] = [];
const emptyMarks: ChartMarker[] = [];

function useClosedPoints(rows: Bar[], frame: string, study: StudyOptions) {
  const active = selectedStudies(study).length>0;
  const cache = useMemo(()=>active ? new ClosedStudies(frameMinutes[frame]*60000,study.period) : null,[active,frame,study.period]);
  const [result,set] = useState<{cache:ClosedStudies; points:StudyPoint[]} | null>(null);
  useEffect(()=>{
    if(!cache){set(null);return;}
    let next: number | undefined;
    const engine=cache;
    function calculate() {
      const points=engine.read(rows,192);
      if (points.length<rows.length) {
        // Price can already paint. Keep the previous range only for a prepend.
        set(old=>old?.cache===engine && old.points[0]?.ts>rows[0].ts?old:null);
        next=window.setTimeout(calculate,0);
      } else {
        set(old=>old?.cache===engine && old.points===points ? old : {cache:engine,points});
      }
    }
    calculate();
    return ()=>window.clearTimeout(next);
  },[cache,rows]);
  return result?.cache===cache ? result.points : emptyPoints;
}

export function LiveChart(props: React.ComponentProps<typeof Chart>) {
  const [rows, setRows] = useState<Bar[]>([]);
  const [state, setState] = useState<HistoryControl["state"]>("ready");
  const gate = useRef<HistoryControl["state"]>("ready");
  const request = useRef<AbortController | null>(null);
  const earliest = rows[0]?.ts;
  const { symbol, frame, bars } = props;
  useEffect(() => {
    if (bars.length) setRows(previous => mergeBars(previous, bars));
  }, [bars]);
  useEffect(() => () => {
    request.current?.abort();
    gate.current = "ready";
  }, []);
  const earlier = useCallback(async () => {
    if (!earliest || gate.current === "end" || gate.current === "loading") return;
    gate.current = "loading";
    setState("loading");
    const ctl = new AbortController();
    request.current = ctl;
    try {
      const query = new URLSearchParams({symbol, frame, before: String(earliest)});
      const res = await fetch("/api/v1/market/history?" + query, {signal: ctl.signal});
      if (!res.ok) throw Error();
      const page: {bars: Bar[]; has_more: boolean} = await res.json();
      if (ctl.signal.aborted) return;
      setRows(previous => mergeBars(previous, page.bars));
      gate.current = page.has_more ? "ready" : "end";
      setState(gate.current);
    } catch {
      if (ctl.signal.aborted) return;
      gate.current = "error";
      setState("error");
    }
  }, [symbol, frame, earliest]);
  const started = useRef(false);
  useEffect(() => {
    if (!earliest || started.current) return;
    started.current = true;
    void earlier();
  }, [earlier, earliest]);
  const points=useClosedPoints(rows,frame,props.study);
  const markers=props.studies?.markers || emptyMarks;
  const coverage=props.studies?.coverage;
  const studies=useMemo(()=>({points,markers,coverage}),[points,markers,coverage]);
  return <Chart {...props} studies={studies} bars={rows} history={{ earlier, state }} />;
}

export function Chart({
  link,
  bars,
  light,
  line,
  symbol,
  frame,
  digits = 2,
  averages = false,
  anchor = null,
  study,
  studies: baseStudies,
  history,
  positions, aiPlan, timingClock,
  priceAlerts = false, latestPrice, tickSize, protection, onProtection,
}: {
  priceAlerts?: boolean; latestPrice?: number | null; tickSize?: number;
  protection?: Protection;
  onProtection?: (value: Protection) => void;
  positions?: Position[];
  aiPlan?: ChartPlan | null;
  timingClock?:number;
  history?: HistoryControl;
  link?: EventTarget;
  bars: Bar[];
  light: boolean;
  line: boolean;
  symbol: string;
  frame: string;
  digits?: number;
  averages?: boolean;
  anchor?: number | null;
  study: StudyOptions;
  studies: StudyData | null | undefined;
}) {
  const locale = useLanguage();
  const maPeriods=averagePeriods(study);
  const historyRef = useRef(history);
  historyRef.current = history;
  const host = useRef<HTMLDivElement>(null);
  const [alertPlot, setAlertPlot] = useState<AlertPlot | null>(null);
  const [selectedSlot, setSelectedSlot] = useState<number | null>(null);
  const [preferred,setPreferred] = useState("");
  const stride = (frameMinutes[frame] || 1) * 60000;
  const {data:studies,viewport:observe,visible,status} = useChartWindow(!!history,symbol,frame,stride,study,baseStudies);
  const [range, setRange] = useState("");
  const [tool, setTool] = useState<Tool>(null);
  const toolRef = useRef(tool);
  toolRef.current = tool;
  const setDrawing = useCallback((armed: boolean) => setTool(armed ? "alert" : null), []);
  const viewport = useRef<{ key: string; from: number; to: number } | null>(null);
  const [cursor, setCursor] = useState<number | null>(null);
  const chartRef = useRef<ReturnType<typeof createChart> | null>(null);
  const [selectedAnnotation, setSelectedAnnotation] = useState<Annotation | null>(null);
  const annotations = !anchor && aiPlan?.symbol === symbol && aiPlan.frame === frame ? aiPlan.annotations : undefined;
  const hasGuide = !!annotations && !!aiPlan && !!timingClock && !link && !anchor;
  const activeAnnotation = selectedAnnotation && annotations?.includes(selectedAnnotation) ? selectedAnnotation : null;
  const [aiPlot, setAiPlot] = useState<AlertPlot | null>(null);
  const updatePositions = useRef<((positions?: Position[]) => void) | null>(null);
  const draw = useRef<
    ((bars: Bar[], data: StudyData | null | undefined) => void) | null
  >(null);
  useEffect(() => {
    setSelectedSlot(null);
    if (!host.current) return;
    const page = [symbol, frame, anchor].join("/");
    const chart = createChart(host.current, {
      autoSize: true,
      layout: {
        background: {
          type: ColorType.Solid,
          color: light ? "#ffffff" : "#101a29",
        },
        textColor: light ? "#4b5e78" : "#a9bace",
        panes: {
          enableResize: true,
          separatorColor: light ? "#dbe3ee" : "#29384e",
          separatorHoverColor: light ? "#aeccff" : "#47678e",
        },
        fontFamily: "'IBM Plex Mono', Consolas, monospace",
        fontSize: 12,
        attributionLogo: true,
      },
      grid: {
        vertLines: { color: light ? "#f1f4f9" : "#1b283b" },
        horzLines: { color: light ? "#e9eef5" : "#202e40" },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#8092ac", style: LineStyle.Dashed, labelBackgroundColor: "#245ad7" },
        horzLine: { color: "#8092ac", style: LineStyle.Dashed, labelBackgroundColor: "#245ad7" },
      },
      rightPriceScale: {
        borderVisible: false,
        scaleMargins: { top: 0.08, bottom: study.volume===false ? .08 : .22 },
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: frame === "1s",
        borderVisible: false,
        tickMarkFormatter: (time: Time, kind: TickMarkType) => {
          if (typeof time !== "number") return null;
          const stamp = beijingDateTime(time * 1000, true);
          if (frame === "1d" || stamp.endsWith("00:00:00")) {
            if (kind === TickMarkType.Year || stamp.slice(5, 10) === "01-01")
              return stamp.slice(0, 4);
            return stamp.slice(5, 10);
          }
          return stamp.slice(11, frame === "1s" ? 19 : 16);
        },
        rightOffset: link ? 2 : 4,
        barSpacing: link ? 7 : 9,
        minBarSpacing: 1,
        shiftVisibleRangeOnNewBar: true,
      },
      localization: {
        locale,
        timeFormatter: (t: number) =>
          beijingDateTime(t * 1000, frame === "1s").slice(5),
      },
    });
    chartRef.current = chart;
    const priceFormat = {
      type: "price" as const,
      precision: digits,
      minMove: 10 ** -digits,
    };
    const candle = line
      ? null
      : chart.addSeries(CandlestickSeries, {
          upColor: light ? "#008578" : "#21b7a2",
          downColor: light ? "#d34a53" : "#ff6d75",
          wickUpColor: light ? "#007465" : "#31cbb5",
          wickDownColor: light ? "#bf3a47" : "#fb7a85",
          borderVisible: false,
          priceFormat,
        });
    const priceLine = line
      ? chart.addSeries(LineSeries, {
          color: light ? "#245ad7" : "#83adff",
          lineWidth: 2,
          priceFormat,
        })
      : null;
    const main = candle || priceLine!;
    const plot = {chart, series: main, disposed: false};
    setAiPlot(plot);
    const alarm: AlertPlot | null = priceAlerts ? plot : null;
    setAlertPlot(alarm);
    const markers = createSeriesMarkers(main, []);
    let positionLines: IPriceLine[] = [];
    updatePositions.current = (holdings = []) => {
      for (const priceLine of positionLines) main.removePriceLine(priceLine);
      positionLines = [];
      for (const pos of holdings) {
        const side = ui(positionSide(pos));
        const color = pos.side === "long" ? "#19a66b" : "#d74f76";
        const entry = Number(pos.avgPx);
        if (Number.isFinite(entry) && entry > 0)
          positionLines.push(main.createPriceLine({ price: entry, color, lineWidth: 1,
            lineStyle: LineStyle.Solid, axisLabelVisible: true, title: side + ui(" 开仓") }));
        for (const t of positionTriggers(pos))
          positionLines.push(main.createPriceLine({ price: Number(t.price), color, lineWidth: 1,
            lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: side + " " + ui(t.label) }));
      }
    };
    const extra = selectedStudies(study).flatMap(({study:indicator, pane,offset}) =>
      indicator?.fields.map(([key], i) => {
        const style=stroke(study,indicator.key+"_"+key,studyColor(pane,i+offset,light),pane && !i ? 2 : 1);
        const options = {
          color:style.color, visible:!style.hidden, priceLineVisible: false, lastValueVisible: false,
          priceFormat: !pane || indicator.price ? priceFormat
            : { type: "price" as const, precision: 2, minMove: 0.01 },
        };
        const line = (key === "macd_hist" || key==="volume")
          ? chart.addSeries(HistogramSeries, options, pane)
          : chart.addSeries(LineSeries, {
            ...options, lineWidth:style.width, lineStyle:dash(style.pattern),crosshairMarkerRadius:3,
            lineVisible:key!=="sar", pointMarkersVisible:key==="sar",pointMarkersRadius:style.width+1,
          }, pane);
        if (pane && i === 0) {
          line.priceScale().applyOptions({scaleMargins: {top: 0.13, bottom: 0.13}});
          for (const price of indicator.levels ?? [])
            line.createPriceLine({ price, lineStyle: LineStyle.Dashed, lineWidth: 1,
              color: light ? "#a1aec4" : "#5b7090", axisLabelVisible: false });
        }
        return {key, line};
      }) || [],
    );
    if (chart.panes().length > 1) {
      chart.panes()[0].setStretchFactor(3);
      chart.panes().slice(1).forEach(p=>p.setStretchFactor(1));
    }
    const alpha=Math.round(255*(study.volumeOpacity??50)/100).toString(16).padStart(2,"0");
    const volumePoint = (r: Bar) => ({
      time: (r.ts / 1000) as UTCTimestamp,
      value: r.vol,
      color: (r.c >= r.o ? "#159c91" : "#e05f69")+alpha,
    });
    const volume = chart.addSeries(HistogramSeries, {
      visible:study.volume!==false,
      priceScaleId: "volume",
      priceFormat: { type: "volume" },
      priceLineVisible: false,
      lastValueVisible: false,
    });
    volume
      .priceScale()
      .applyOptions({ scaleMargins: { top: 0.83, bottom: 0 } });
    const stride = (frameMinutes[frame] || 1) * 60000;
    const averagePoint = (rows: Bar[], index: number, n: number) => {
      const value = movingAverage(rows, index, n, stride);
      const time = (rows[index].ts / 1000) as UTCTimestamp;
      return value === null ? {time} : {time, value};
    };
    const overlays = averages
      ? maPalette(light).map((color,i) => {
          const style=stroke(study,"ma"+i,color);
          return chart.addSeries(LineSeries, {
            color:style.color,
            visible:!style.hidden,
            lineStyle:dash(style.pattern),
            lineWidth:style.width,
            priceLineVisible: false,
            lastValueVisible: false,
            crosshairMarkerVisible: false,
            priceFormat,
          });
        })
      : [];
    const node = host.current;
    let drawn: Bar[] = [];
    const markedSlots = new Set<number>();
    chart.subscribeClick(p => {
      if (toolRef.current && toolRef.current !== "alert") return;
      if (alarm?.click?.(p) || !(study.markers || study.signals)) return;
      const id = p.hoveredInfo?.objectId ?? p.hoveredObjectId;
      const slot = typeof id === "string" && id.startsWith("study:")
        ? Number(id.split(":")[1]) : typeof p.time === "number" ? p.time * 1000 : NaN;
      setPreferred("");
      setSelectedSlot(markedSlots.has(slot) ? slot : null);
    });
    let lastStudies: StudyData | null | undefined;
    let initial = true;
    let interacted = false;
    const manual = () => { interacted = true; };
    node.addEventListener("pointerdown", manual);
    node.addEventListener("wheel", manual, { passive: true });
    if (!link && (study.markers||study.signals)) {
      chart.timeScale().subscribeVisibleTimeRangeChange(r=>{
        if(r && typeof r.from==="number" && typeof r.to==="number") observe(r.from*1000,r.to*1000);
      });
    }
    chart.timeScale().subscribeVisibleLogicalRangeChange(range => {
      const control = historyRef.current;
      if (interacted && range && range.from < 16 && control?.state === "ready")
        control.earlier();
    });
    draw.current = (rows, studyData) => {
      const started = performance.now();
      const prior = drawn;
      const prepended = prior.length && rows.length && rows[0].ts < prior[0].ts;
      const previousRange = prepended ? chart.timeScale().getVisibleLogicalRange() : null;
      drawn = rows;
      const last = rows.at(-1);
      const previousPoints=lastStudies?.points;
      const updates=studyData?.points;
      if (
        prior===rows && previousPoints && updates && lastStudies?.markers===studyData?.markers &&
        previousPoints.length>=2 && updates.length===rows.length &&
        previousPoints.length<=updates.length && previousPoints.length+1>=updates.length
      ) {
        const tail=previousPoints.length-1;
        // Shared prefix references are produced only by the incremental engine.
        if (previousPoints[tail-1]===updates[tail-1] && previousPoints[tail].ts===updates[tail].ts) {
          for (const {key,line} of extra) {
            for(let i=tail;i<updates.length;i++) if(previousPoints[i]!==updates[i])
              line.update(studyPoint(updates[i],key));
          }
          lastStudies=studyData;
          recordChartUpdate(symbol,rows.length,started,"末根增量");
          return;
        }
      }
      if (
        last &&
        prior.length > 0 && (prior.length === rows.length || prior.length + 1 === rows.length) &&
        studyData === lastStudies &&
        prior.every((r, i) => i === prior.length - 1 ? r.ts === rows[i].ts : sameBar(r, rows[i]))
      ) {
        const first = sameBar(prior[prior.length-1],rows[prior.length-1]) ? prior.length : prior.length-1;
        if (first===rows.length) return;
        for(let at=first;at<rows.length;at++) {
          const bar=rows[at];
          candle?.update(candlePoint(bar));
          priceLine?.update({time:(bar.ts/1000) as UTCTimestamp,value:bar.c});
          volume.update(volumePoint(bar));
          overlays.forEach((overlay,i) => overlay.update(averagePoint(rows,at,maPeriods[i])));
        }
        recordChartUpdate(symbol, rows.length, started, "末根增量");
        return;
      }
      lastStudies = studyData;
      if (rows !== prior) {
        candle?.setData(rows.map(candlePoint));
        priceLine?.setData(rows.map(r => ({time: (r.ts / 1000) as UTCTimestamp, value: r.c})));
        volume.setData(rows.map(volumePoint));
        overlays.forEach((overlay, index) => {
          overlay.setData(rows.map((_, i) => averagePoint(rows, i, maPeriods[index])));
        });
      }
      const visible = new Set(rows.map((r) => r.ts));
      for (const { key, line } of extra) {
        if (rows===prior && updates===previousPoints) continue;
        line.setData(
          (studyData?.points || [])
            .filter((p) => visible.has(p.ts))
            .map((p) => studyPoint(p,key)),
        );
      }
      const groups = new Map<number, Map<MarkerTone, Set<string>>>();
      const events = new Map<number, { count: number; score: number; posts:number }>();
      const add = (ts: number, tone: MarkerTone, label: string) => {
        const slot = Math.floor(ts / stride) * stride;
        if (!visible.has(slot)) return;
        const group = groups.get(slot) ?? new Map<MarkerTone, Set<string>>();
        const labels = group.get(tone) ?? new Set<string>();
        labels.add(label);
        group.set(tone, labels);
        groups.set(slot, group);
      };
      markedSlots.clear();
      if (study.markers || study.signals) {
        for (const m of visibleMarkers(studyData?.markers || [],study)) {
          if (m.kind==="event") {
            const slot = Math.floor(m.ts / stride) * stride;
            if (!visible.has(slot)) continue;
            const prev = events.get(slot);
            events.set(slot, {count:(prev?.count || 0)+1,score:Math.max(prev?.score || 0,m.score || 0),
              posts:(prev?.posts || 0)+Number(m.source==="X")});
          } else add(m.ts, ...markerSign(m));
        }
        // Keep every candle clickable. Give scarce text space to major events
        // first, even when many low-priority headlines arrive in one minute.
        const indices = new Map(rows.map((r,i)=>[r.ts,i]));
        const occupied:number[]=[];
        const priority = (m:{posts:number;score:number})=>m.score>=4 ? 5+ m.score : m.posts ? 4 : m.score;
        const byImportance = [...events].sort(([a,x],[b,y])=> priority(y)-priority(x) || b-a);
        for (const [slot,entry] of byImportance) {
          const i=indices.get(slot)!;
          const show=occupied.every(j=>Math.abs(j-i)>=9);
          if (show) occupied.push(i);
          const kind=entry.posts===entry.count ? "X" : entry.posts ? ui("事件 · X") : ui("事件");
          const label=entry.score>=4 ? kind+" "+entry.score+"/5" : kind;
          add(slot,entry.posts===entry.count?"post":"event",show ? label+(entry.count>1 ? " ×"+entry.count : "") : "");
        }
        for (const slot of groups.keys()) markedSlots.add(slot);
      }
      if (anchor) add(anchor, "anchor", ui("定位"));
      const style: Record<MarkerTone, Pick<SeriesMarker<Time>, "shape" | "color">> = {
        up: {shape: "arrowUp", color: light ? "#08754c" : "#42cd93"},
        down: {shape: "arrowDown", color: light ? "#ba2456" : "#ff6889"},
        flat: {shape: "square", color: light ? "#566276" : "#adb8c8"},
        unknown: {shape: "circle", color: light ? "#637375" : "#99a7ab"},
        event: {shape:"square",color: light ? "#9c5700" : "#ffc456"},
        post: {shape:"square",color: light ? "#6651bb" : "#c2afff"},
        anchor: {shape: "circle", color: "#e9b254"},
      };
      const signs: SeriesMarker<Time>[] = [];
      for (const [ts, group] of [...groups].sort(([a], [b]) => a - b)) {
        for (const [tone, labels] of group) {
          signs.push({
            ...style[tone], time: (ts / 1000) as UTCTimestamp,
            ...(tone==="event" && (events.get(ts)?.score || 0)<4 ? {size:0.65} : {}),
            id: "study:" + ts + ":" + tone, position: tone === "up" ? "belowBar" : "aboveBar",
            text: [...labels].join("·"),
          });
        }
      }
      markers.setMarkers(signs);
      if (rows.length && (initial || (prepended && !interacted && historyRef.current))) {
        const width = chart.timeScale().width() || node.clientWidth;
        const count = Math.max(36, Math.floor(width / (link ? 7 : 9)));
        const saved = viewport.current;
        const restore = initial && saved?.key === page;
        chart.timeScale().setVisibleLogicalRange(restore
          ? {from: saved.from, to: saved.to}
          : {from: anchor ? 0 : Math.max(0, rows.length - count), to: rows.length + (link ? 1 : 3)});
        if (restore) interacted = true;
        initial = false;
      } else if (previousRange) {
        const shift = rows.findIndex(row => row.ts === prior[0].ts);
        if (shift >= 0) chart.timeScale().setVisibleLogicalRange({
          from: previousRange.from + shift, to: previousRange.to + shift,
        });
      }
      if (rows.length)
        recordChartUpdate(symbol, rows.length, started, "窗口重绘");
    };
    setCursor(null);
    let following = false;
    const syncCursor = (e: Event) => {
      const { from, ts } = (
        e as CustomEvent<{ from: string; ts: number | null }>
      ).detail;
      if (from === symbol) return;
      const bar = drawn.find((r) => r.ts === ts);
      following = true;
      try {
        if (bar)
          chart.setCrosshairPosition(
            bar.c,
            (bar.ts / 1000) as UTCTimestamp,
            main,
          );
        else chart.clearCrosshairPosition();
        setCursor(ts);
      } finally {
        following = false;
      }
    };
    const syncRange = (e: Event) => {
      const { source, from, to } = (
        e as CustomEvent<{
          source: string;
          from: UTCTimestamp;
          to: UTCTimestamp;
        }>
      ).detail;
      if (source === symbol || !drawn.length || from >= to) return;
      following = true;
      try {
        chart.timeScale().setVisibleRange({ from, to });
      } finally {
        following = false;
      }
    };
    const clearPeer = () =>
      link?.dispatchEvent(
        new CustomEvent("cursor", { detail: { from: symbol, ts: null } }),
      );
    chart.subscribeCrosshairMove((p) => {
      if (following) return;
      const ts = typeof p.time === "number" ? p.time * 1000 : null;
      setCursor(ts);
      if (link && p.sourceEvent)
        link.dispatchEvent(
          new CustomEvent("cursor", { detail: { from: symbol, ts } }),
        );
    });
    if (link) {
      link.addEventListener("cursor", syncCursor);
      link.addEventListener("range", syncRange);
      node.addEventListener("pointerleave", clearPeer);
      chart.timeScale().subscribeVisibleTimeRangeChange((r) => {
        if (!r || typeof r.from !== "number" || typeof r.to !== "number")
          return;
        const stamp = (t: number) =>
          beijingDateTime(t * 1000, frame === "1s").slice(5);
        setRange(stamp(r.from) + ui(" 至 ") + stamp(r.to) + ui(" 北京时间"));
        if (!following && node.matches(":hover"))
          link.dispatchEvent(
            new CustomEvent("range", {
              detail: { source: symbol, from: r.from, to: r.to },
            }),
          );
      });
    }
    return () => {
      link?.removeEventListener("cursor", syncCursor);
      link?.removeEventListener("range", syncRange);
      node.removeEventListener("pointerdown", manual);
      node.removeEventListener("wheel", manual);
      node.removeEventListener("pointerleave", clearPeer);
      updatePositions.current = null;
      draw.current = null;
      chartRef.current = null;
      const lastView = chart.timeScale().getVisibleLogicalRange();
      if (lastView && drawn.length) viewport.current = {key: page, ...lastView};
      plot.disposed = true;
      chart.remove();
    };
  }, [light, line, symbol, frame, digits, averages, anchor, study, link, priceAlerts, locale]);
  useEffect(() => {
    draw.current?.(bars, studies);
  }, [
    bars,
    light,
    line,
    symbol,
    frame,
    digits,
    averages,
    anchor,
    study,
    studies,
    link,
    priceAlerts,
  ]);
  useEffect(() => {
    updatePositions.current?.(positions);
  }, [positions, light, line, symbol, frame, digits, averages, anchor, study, link, priceAlerts, locale]);
  useEffect(() => {
    if (!annotations?.length || !aiPlot || aiPlot.disposed) return;
    const primitive = overlay(aiPlot.chart, price => aiPlot.series.priceToCoordinate(price),
      activeAnnotation ? [activeAnnotation] : annotations, light);
    aiPlot.series.attachPrimitive(primitive);
    return () => { if (!aiPlot.disposed) aiPlot.series.detachPrimitive(primitive); };
  }, [annotations, activeAnnotation, aiPlot, light, locale]);
  const availableSlots = useMemo(() => new Set((study.markers||study.signals) ? bars.map(bar => bar.ts) : []), [study.markers, study.signals, bars]);
  const latestMarker = (study.markers||study.signals) ? visibleMarkers(studies?.markers||[],study).reverse().find(m =>
    availableSlots.has(Math.floor(m.ts / stride) * stride)) : undefined;
  const selectedMarkers = (study.markers||study.signals) && selectedSlot !== null && availableSlots.has(selectedSlot)
    ? visibleMarkers(studies?.markers || [],study).filter(m => Math.floor(m.ts / stride) * stride === selectedSlot)
        .sort((a,b)=>Number(markerKey(b)===preferred)-Number(markerKey(a)===preferred) || Number(a.kind==="signal")-Number(b.kind==="signal")) : [];
  useEffect(() => {
    if (selectedSlot === null) return;
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") setSelectedSlot(null); };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [selectedSlot]);
  const byTime = useMemo(() => new Map(bars.map((b, i) => [b.ts, i])), [bars]);
  const points = useMemo(() => new Map(studies?.points.map(p => [p.ts, p])), [studies]);
  const slot = cursor ?? (anchor ? Math.floor(anchor / stride) * stride : bars.at(-1)?.ts);
  const index = slot == null ? -1 : byTime.get(slot) ?? -1;
  const b = bars[index];
  const previous = bars[index - 1];
  const usePrevious = !anchor && cursor == null && b && !b.closed &&
    previous?.closed && b.ts - previous.ts === stride;
  const readAt = usePrevious ? index - 1 : index;
  const point = bars[readAt]?.closed ? points.get(bars[readAt].ts) : undefined;
  return (
    <>
      {positions && positions.length > 0 && <div className="chart-holdings" aria-label={ui("当前合约持仓")}>
        {positions.map(pos => <div key={positionKey(pos)}>
          <b className={pos.side === "long" ? "pos" : "neg"}>{ui(positionSide(pos))} {pos.lever && ui(pos.lever + "×")}</b>
          <span>{ui(pos.pos.replace(/^[-+]/,""))} {symbol.replace(/USDT$/, "")}</span><span>{ui("开仓")} {ui(pos.avgPx || "—")}</span>
          <span>{ui("浮盈亏")} <strong className={pnlTone(pos)}>{positionPnl(pos)}</strong></span>
        </div>)}
      </div>}
      {priceAlerts && <PriceAlerts key={symbol} symbol={symbol} plot={alertPlot} last={latestPrice}
        drawing={tool === "alert"} setDrawing={setDrawing}
        tick={tickSize || 10 ** -digits} digits={digits} hasBars={bars.length > 0} />}
      <div className="ohlc cd-ohlc">
        <span>{b ? beijingDateTime(b.ts, frame === "1s").slice(5) : labelTime(cursor)} {ui("北京时间")}</span>
        {[
          [ui("开"), b?.o],
          [ui("高"), b?.h],
          [ui("低"), b?.l],
          [ui("收"), b?.c],
        ].map(([s, v]) => (
          <span key={s}>
            {s} <b>{fmt(v, digits)}</b>
          </span>
        ))}
        {b && b.o > 0 && <strong className={b.c >= b.o ? "pos" : "neg"}>
          {b.c >= b.o ? "+" : ""}{fmt((b.c / b.o - 1) * 100)}%
        </strong>}
        <span>{ui("量")} <b>{fmt(b?.vol)}</b> {symbol.replace(/USDT$/, "")}</span>
        <span>
          {b
            ? b.closed
              ? ui("已收盘")
              : ui("未收盘")
            : (cursor != null || anchor) && bars.length
              ? ui("定位时段缺少 K 线")
              : ui("等待 K 线")}
        </span>
      </div>
      <StudyReadout opts={study} point={point} digits={digits} light={light} previous={!!usePrevious}/>
      {!link && visible && (study.markers||study.signals) && <ContextStrip visible={visible}
        stride={stride} study={study} status={status} available={availableSlots} markers={studies?.markers||emptyMarks}
        choose={m=>{setPreferred(markerKey(m));setSelectedSlot(Math.floor(m.ts/stride)*stride)}} />}
      <div className="ai-chart-frame">
        <div className={annotations?.length || hasGuide ? "ai-chart-body with-legend" : "ai-chart-body"}>
          <div className={link ? "chart-plot-wrap" : "chart-plot-wrap cd-workspace"}>
            {!link && <ChartTools key={symbol + "/" + frame} plot={aiPlot} symbol={symbol} frame={frame}
              light={light} tick={tickSize || 10 ** -digits} digits={digits} ready={!!bars.length}
              mode={tool} choose={setTool} protection={protection} onProtection={onProtection}/>}
            <div className="plot" style={link ? undefined : {minHeight: "var(--plot-floor, "+(550+selectedStudies(study).filter(s=>s.pane).length*112)+"px)"}} ref={host} role="img" aria-label={ui(symbol + " " + frame) + ui(" K 线和成交量")} />
            {selectedMarkers.length > 0 && <MarkerDetail key={selectedSlot+preferred} records={selectedMarkers}
              symbol={symbol} digits={digits} close={() => setSelectedSlot(null)} />}
          </div>
          {annotations && (!!annotations.length || hasGuide) && <aside className="ai-chart-legend" aria-label={ui("AI 标注价位")}>
            <div className="ai-legend-heading">
              <strong>{ui("标注价位")}</strong>
              {activeAnnotation && <button onClick={() => setSelectedAnnotation(null)}>{ui("显示全部")}</button>}
            </div>
            {annotations.slice().sort((a, b) => b.high - a.high || b.low - a.low).map(a =>
              <button type="button" key={[a.kind, a.side, a.start, a.end, a.high, a.low].join("/")}
                className="ai-legend-row" aria-pressed={activeAnnotation === a}
                title={beijingDateTime(a.start) + ui(" 北京时间 · 点击单独查看")}
                onClick={() => setSelectedAnnotation(activeAnnotation === a ? null : a)}>
                <span><i className={a.side==="neutral" ? "neutral" : a.side === "bull" || a.side === "sell" ? "bull" : "bear"}/>{ui(annotationLabel(a))}</span>
                <b>{fmt(a.end_low ?? a.low, digits)}{a.low !== a.high && ui(" – " + fmt(a.end_high ?? a.high, digits))}</b>
                {a.kind==="triangle" && <small>{ui("末根收敛范围")}</small>}
              </button>)}
            {hasGuide && !activeAnnotation && <TimingGuide symbol={symbol} clock={timingClock!}
              plot={aiPlot} light={light} digits={digits} dataReady={!!bars.length && aiPlan?.status==="ok"}/>}
            <section className="legend-guide">
              <strong>{activeAnnotation ? ui("如何读这个标记") : ui("读图提示")}</strong>
              {aiPlan?.close != null && <p>{ui("分析收盘价")} <b>{fmt(aiPlan.close,digits)}</b><br/>
                {ui("使用")} {aiPlan.bars_used} {ui("根已收盘 K 线")}</p>}
              {activeAnnotation ?
                <><small>{beijingDateTime(activeAnnotation.start)} {ui("起")}</small>
                 <p>{ui(readingNotes[activeAnnotation.kind])}</p>
                 {activeAnnotation.touches===1 && <p>{ui("只有一个已确认拐点，后续回踩仍需验证。")}</p>}</> :
                <><p>{annotations.length ? ui("点上方任一价位，单独查看它在图中的位置和判定依据。") : ui("当前没有可确认的结构标注。")}</p>
                {annotations.some(a=>a.kind==="triangle") && <p>{ui(readingNotes.triangle)}</p>}</>}
            </section>
          </aside>}
        </div>
      </div>
      {link && (
        <small className="paired-range" aria-label={ui("可见时间窗")}>
          {ui(range)}
        </small>
      )}
      <div className="chart-credit">
        <span className="cd-ma">{study.volume!==false && ui("成交量 · ") + symbol.replace(/USDT$/, "")}
          {averages && maPalette(light).map((defaultColor, i) => {
            const {color,hidden}=stroke(study,"ma"+i,defaultColor);
            if(hidden)return null;
            const n = maPeriods[i];
            const value = movingAverage(bars, readAt, n, stride);
            return <b key={i} style={{color}} tabIndex={0}
              title={(usePrevious ? ui("上根收盘") : ui("当前选中")) + " · " + n + ui(" 根连续收盘均值 ") + fmt(value, digits)}>
              MA {n}
            </b>;
          })}
        </span>
        {history && <div className="chart-history">
          <span>{ui("已载入")} {bars.length} {ui("根")}</span>
          <button type="button" disabled={history.state === "loading" || history.state === "end" || !bars.length}
            onClick={history.earlier}>{ui(({ready: "加载更早", loading: "读取中…", end: "已到存档起点", error: "重试历史数据"})[history.state])}</button>
          <button type="button" onClick={() => chartRef.current?.timeScale().scrollToRealTime()}>{ui("回到最新")}</button>
        </div>}
        {latestMarker && study.markers && <span className="plot-event-legend" title={ui("点击方块查看报道和影响，同根 K 线的事件合并展示。大方块表示 4 至 5 分。")}>{ui("■ 事件")}</span>}
        {latestMarker && <button type="button" onClick={() => {setPreferred("");setSelectedSlot(Math.floor(latestMarker.ts / stride) * stride)}}>{ui("查看最新标记")}</button>}
        <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">
          TradingView Lightweight Charts™
        </a>
      </div>
    </>
  );
}
