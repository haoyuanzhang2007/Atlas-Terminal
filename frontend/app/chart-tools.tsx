"use client";

import { ui } from "./language";
import { useCallback, useEffect, useRef, useState } from "react";
import { LineStyle, type IPriceLine, type MouseEventParams } from "lightweight-charts";
import {
  ArrowUpRight, Circle, AlignJustify, MoveUpRight, Ruler, Triangle, Crosshair, List, Minus, Plus, RectangleHorizontal, RotateCcw, ShieldMinus,
  Target, Trash2, TrendingUp, Type, Undo2, X, ZoomIn, ZoomOut,
} from "lucide-react";
import { type AlertPlot } from "./price-alerts";
import { markLayer, MAX_MARKS, readMarks, snapped, type Mark, type Protection, type Tool } from "./chart-marks";
import { beijingDateTime } from "./time";
import { fmt } from "./types";

type Draft = keyof Protection;
const labels = {
  ray:"射线", fib:"斐波那契回撤", ellipse:"椭圆", arrow:"箭头", measure:"涨跌幅测量", triangle:"收敛三角形",
  level: "水平线", trend: "趋势线", zone: "矩形区间", note: "文字标注",
  stop: "画止损", take: "画止盈",
};
const tools = { ray:MoveUpRight, fib:AlignJustify, ellipse:Circle, arrow:ArrowUpRight, measure:Ruler, triangle:Triangle, level: Minus, trend: TrendingUp, zone: RectangleHorizontal, note: Type,
  stop: ShieldMinus, take: Target };
const colors = { stop: "#d34a53", take: "#008578" };
const draft = (tool: Tool): tool is Draft => tool === "stop" || tool === "take";
const draftName = (side: Draft) => side === "stop" ? "止损草稿" : "止盈草稿";

export function ChartTools({
  plot, symbol, frame, light, tick, digits, mode, choose, protection, onProtection, ready,
}: {
  plot: AlertPlot | null; symbol: string; frame: string; light: boolean; tick: number;
  digits: number; mode: Tool; choose: (tool: Tool) => void;
  protection?: Protection; onProtection?: (v: Protection) => void; ready: boolean;
}) {
  const key = "atlas.marks.v1/" + symbol + "/" + frame;
  const [marks, setMarks] = useState<Mark[]>([]);
  const [error, setError] = useState("");
  const [start, setStart] = useState<Mark["start"] | null>(null);
  const [note, setNote] = useState("");
  const noteDialog = useRef<HTMLDialogElement>(null);
  const list = useRef<HTMLDialogElement>(null);
  const update = useRef(onProtection);
  update.current = onProtection;
  const trading = !!(onProtection && protection);
  const stop = protection?.stop ?? "", take = protection?.take ?? "";

  useEffect(() => {
    try {
      setMarks(readMarks(localStorage.getItem(key)));
    } catch {
      setError("标注读取失败，检查浏览器存储权限");
    }
  }, [key]);
  const save = useCallback((next: Mark[]) => {
    setMarks(next);
    try {
      localStorage.setItem(key, JSON.stringify(next));
      setError("");
    } catch {
      setError("标注仅在当前页面有效，浏览器存储不可用");
    }
  }, [key]);
  const select = useCallback((next: Tool) => {
    setStart(null);
    choose(next);
  }, [choose]);

  useEffect(() => {
    setStart(null);
    if (!mode || mode === "alert") return;
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") select(null); };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [select, mode]);

  useEffect(() => {
    if (!plot || plot.disposed || !ready) return;
    const {series, chart} = plot;
    const layer = markLayer(plot, marks.filter(m => m.kind !== "level"), light);
    series.attachPrimitive(layer.primitive);
    const levels = marks.filter(m => m.kind === "level").map(m =>
      series.createPriceLine({price: m.start.price, color: light ? "#245ad7" : "#8ab1ff",
        lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: "参考"}));
    let temporary: IPriceLine | undefined;
    const position = (event: MouseEventParams) => {
      if (!event.point || (event.paneIndex ?? 0) !== 0) return null;
      const px = snapped(series.coordinateToPrice(event.sourceEvent?.localY ?? event.point.y), tick, digits);
      if (!px || typeof event.time !== "number") return null;
      return {ts: event.time * 1000, price: Number(px)};
    };
    const move = (event: MouseEventParams) => {
      if (!mode || mode === "alert") return;
      const point = position(event);
      if (draft(mode)) {
        if (!point) {
          if (temporary) series.removePriceLine(temporary);
          temporary = undefined;
        } else if (temporary) temporary.applyOptions({price: point.price});
        else temporary = series.createPriceLine({price: point.price, color: colors[mode],
          lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: labels[mode]});
      } else {
        layer.preview(point ? { kind: mode, start: start || point, end: start ? point : undefined } : null);
      }
    };
    // Lightweight Charts coalesces a second mouse-up within 500 ms as a double
    // click, even for distant points. Collect each native click while drawing.
    const host = chart.chartElement();
    const pointAt = (e: MouseEvent) => {
      const bounds = host.getBoundingClientRect();
      const x = e.clientX - bounds.left, y = e.clientY - bounds.top;
      const {width, height} = chart.paneSize(0);
      if (x < 0 || x >= width || y < 0 || y >= height) return null;
      const time = chart.timeScale().coordinateToTime(x);
      const px = snapped(series.coordinateToPrice(y), tick, digits);
      if (!px || typeof time !== "number") return null;
      return {ts: time * 1000, price: Number(px)};
    };
    let pressed: MouseEvent | null = null;
    const down = (e: MouseEvent) => {
      pressed = null;
      if (e.button === 0 && pointAt(e)) {
        e.stopPropagation();
        pressed = e;
      }
    };
    const click = (e: MouseEvent) => {
      if (!mode || mode === "alert" || !pressed) return;
      e.stopPropagation();
      const point = pointAt(e);
      if (!point || Math.hypot(e.clientX - pressed.clientX, e.clientY - pressed.clientY) > 5) return;
      if (draft(mode)) {
        if (trading) update.current?.({stop, take, [mode]: point.price.toFixed(digits)});
      } else if (mode === "level") {
        save([...marks, {kind: mode, start: point}]);
      } else if (!start) {
        setStart(point);
        if (mode === "note") {
          setNote("");
          noteDialog.current?.showModal();
        }
        return;
      } else {
        save([...marks, {kind: mode, start, end: point}]);
      }
      select(null);
    };
    if (mode && mode !== "alert") {
      host.addEventListener("mousedown", down, true);
      host.addEventListener("click", click, true);
      chart.subscribeCrosshairMove(move);
    }
    return () => {
      host.removeEventListener("mousedown", down, true);
      host.removeEventListener("click", click, true);
      if (plot.disposed) return;
      chart.unsubscribeCrosshairMove(move);
      series.detachPrimitive(layer.primitive);
      for (const line of levels) series.removePriceLine(line);
      if (temporary) series.removePriceLine(temporary);
    };
  }, [plot, marks, light, mode, start, select, save, tick, digits, stop, take, trading, ready]);

  // Draft lines are never persisted with annotations or sent to the alert API.
  // Move a line locally and commit the changed ticket value only on mouse-up.
  useEffect(() => {
    if (!plot || plot.disposed || !trading || !ready) return;
    const {chart, series} = plot;
    const host = chart.chartElement();
    const lines: {side: Draft; price: number; line: IPriceLine}[] = [];
    for (const side of ["stop", "take"] as const) {
      const price = Number(side === "stop" ? stop : take);
      if (price > 0 && Number.isFinite(price))
        lines.push({side, price, line: series.createPriceLine({price, color: colors[side],
          lineWidth: 2, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: draftName(side)})});
    }
    if (!lines.length) return;
    let dragging: typeof lines[number] | undefined;
    const at = (e: MouseEvent) => {
      const bounds = host.getBoundingClientRect();
      const {width, height} = chart.paneSize(0);
      const x = e.clientX - bounds.left, y = e.clientY - bounds.top;
      return x < 0 || x >= width || y < 0 || y >= height ? null : y;
    };
    const hit = (y: number | null) => y == null ? undefined : lines.find(item => {
      const top = series.priceToCoordinate(item.price);
      return top != null && Math.abs(top - y) <= 5;
    });
    const move = (e: MouseEvent) => {
      if (mode) return;
      const y = at(e);
      host.classList.toggle("cd-drag", !!dragging || !!hit(y));
      if (dragging && y != null) {
        const value = snapped(series.coordinateToPrice(y), tick, digits);
        if (value) dragging.line.applyOptions({price: Number(value)});
      }
    };
    const end = (e?: MouseEvent) => {
      const line = dragging;
      dragging = undefined;
      host.classList.remove("cd-drag");
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", end);
      window.removeEventListener("blur", cancel);
      window.removeEventListener("keydown", escape);
      if (plot.disposed || !line) return;
      const y = e && at(e);
      const value = y == null ? "" : snapped(series.coordinateToPrice(y), tick, digits);
      if (value && Number(value) !== line.price)
        update.current?.({stop, take, [line.side]: value});
      else line.line.applyOptions({price: line.price});
    };
    const cancel = () => end();
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") cancel(); };
    const down = (e: MouseEvent) => {
      if (mode || e.button !== 0 || dragging) return;
      dragging = hit(at(e));
      if (!dragging) return;
      e.stopPropagation();
      e.preventDefault();
      window.addEventListener("mousemove", move);
      window.addEventListener("mouseup", end);
      window.addEventListener("keydown", escape);
      window.addEventListener("blur", cancel);
    };
    const hover = (e: MouseEvent) => { if (!dragging) move(e); };
    host.addEventListener("mousedown", down, true);
    host.addEventListener("mousemove", hover);
    return () => {
      cancel();
      host.removeEventListener("mousedown", down, true);
      host.removeEventListener("mousemove", hover);
      if (!plot.disposed) for (const item of lines) series.removePriceLine(item.line);
    };
  }, [plot, trading, stop, take, mode, tick, digits, ready]);

  const zoom = (factor: number) => {
    if (!plot || plot.disposed) return;
    const scale = plot.chart.timeScale();
    const current = scale.getVisibleLogicalRange();
    if (!current) return;
    const span = Math.max(8, (current.to - current.from) * factor);
    scale.setVisibleLogicalRange({from: current.to - span, to: current.to});
  };
  const reset = () => {
    if (!plot || plot.disposed) return;
    plot.series.priceScale().applyOptions({autoScale: true});
    plot.chart.timeScale().resetTimeScale();
  };

  return <div className="cd-tools" role="group" aria-label={ui("图表标注和缩放")}>
    <button type="button" title={ui("十字光标 · Esc 退出绘图")} aria-label={ui("十字光标")} aria-pressed={!mode}
      onClick={() => select(null)}><Crosshair size={17}/></button>
    {(Object.keys(tools) as (keyof typeof tools)[]).map(id => {
      if (draft(id) && !trading) return null;
      const Icon = tools[id];
      const full = !draft(id) && marks.length >= MAX_MARKS;
      return <button type="button" key={id} aria-label={ui(labels[id])} data-tool={id}
        title={full ? ui("已达 64 个标注，请先在列表删除") : ui(labels[id]) + (draft(id) ? " · 只改下单草稿，拖线可调整" : "")}
        aria-pressed={mode === id} disabled={!ready || full}
        onClick={() => select(mode === id ? null : id)}>
        {draft(id) ? ui(labels[id].slice(1)) : <Icon size={17}/>}
      </button>;
    })}
    <button type="button" disabled={!marks.length} title={ui("撤销上一个手绘标注")} aria-label={ui("撤销上一个标注")}
      onClick={() => { select(null); save(marks.slice(0, -1)); }}><Undo2 size={16}/></button>
    <button type="button" title={ui("管理本机标注 (") + marks.length + ")"} aria-label={ui("标注列表")}
      onClick={() => { select(null); list.current?.showModal(); }}><List size={17}/></button>
    <button type="button" title={ui("放大")} aria-label={ui("放大 K 线")} onClick={() => zoom(0.75)}><ZoomIn size={16}/></button>
    <button type="button" title={ui("缩小")} aria-label={ui("缩小 K 线")} onClick={() => zoom(4 / 3)}><ZoomOut size={16}/></button>
    <button type="button" title={ui("重置时间和价格轴")} aria-label={ui("重置图表")} onClick={reset}><RotateCcw size={16}/></button>

    {mode && mode !== "alert" && <div className="cd-prompt" role="status">
      {ui(labels[mode])}　{draft(mode) ? ui("点击主图填写下单草稿，拖线可调整")
        : mode === "level" ? ui("点击目标价") : mode === "note" ? ui("点击主图添加文字")
        : start ? ui("点击终点") : ui("点击起点")}　{ui("Esc 退出")}
    </div>}
    {error && <div className="cd-prompt" role="alert">{ui(error)}<button onClick={() => setError("")}>{ui("关闭")}</button></div>}
    <dialog ref={noteDialog} className="cd-dialog" aria-label={ui("添加文字标注")} onClose={() => select(null)}>
      <form onSubmit={e => {
        e.preventDefault();
        if (!start || !note.trim()) return;
        save([...marks, {kind: "note", start, text: note.trim()}]);
        noteDialog.current?.close();
      }}>
        <label>{ui("文字标注")} <input autoFocus required placeholder={ui("最多 48 个字符")} value={note}
          onChange={e => setNote(e.target.value)} maxLength={48}/></label>
        <footer><button type="button" onClick={() => noteDialog.current?.close()}>{ui("取消")}</button>
          <button disabled={!note.trim()} type="submit"><Plus size={14}/>{ui("添加标注")}</button></footer>
      </form>
    </dialog>
    <dialog ref={list} className="cd-dialog" aria-label={ui("管理标注")}>
      <header><strong>{symbol}　{frame} {ui("标注")}</strong>
        <button type="button" aria-label={ui("关闭标注列表")} onClick={() => list.current?.close()}><X size={16}/></button>
      </header>
      <small>{ui("保存于当前浏览器，按合约和周期分开。共")} {marks.length} / {MAX_MARKS} {ui("个。")}</small>
      {marks.map((m, i) => <div key={i}>
        <span>{ui(labels[m.kind])}　{m.text}
          <small>{beijingDateTime(m.start.ts, true)} {ui("北京时间")}　{fmt(m.start.price, digits)}
            {m.end && ui(" 至 ") + fmt(m.end.price, digits)}</small>
        </span>
        <button type="button" aria-label={ui("删除标注 ") + (i + 1)} onClick={() => save(marks.filter((_, n) => n !== i))}>
          <Trash2 size={15}/>
        </button>
      </div>)}
    </dialog>
  </div>;
}
