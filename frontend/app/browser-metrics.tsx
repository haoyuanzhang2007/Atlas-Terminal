"use client";
import { ui } from "./language";
import { labelTime } from "./time";
import { useEffect, useState } from "react";
import { fmt } from "./types";

let chartSample: {
  symbol: string;
  points: number;
  mode: string;
  ms: number;
  at: number;
} | null = null;
let startingHeap: number | null = null;
function usedHeap() {
  return (
    (performance as Performance & { memory?: { usedJSHeapSize: number } })
      .memory?.usedJSHeapSize ?? null
  );
}
export function startBrowserMetrics() {
  startingHeap ??= usedHeap();
}
export function recordChartUpdate(
  symbol: string,
  points: number,
  start: number,
  mode: "末根增量" | "窗口重绘",
) {
  chartSample = {
    symbol,
    points,
    mode,
    ms: performance.now() - start,
    at: Date.now(),
  };
}
export function BrowserMetrics() {
  const [heap, setHeap] = useState<number | null>(null);
  useEffect(() => {
    const sample = () => setHeap(usedHeap());
    sample();
    const timer = setInterval(sample, 5000);
    return () => clearInterval(timer);
  }, []);
  return (
    <details className="browser-observations">
      <summary>{ui("本机浏览器性能")}</summary>
      <div className="detail-meta">
        {chartSample
          ? chartSample.symbol +
            ui(" · 最近图表更新 ") +
            labelTime(chartSample.at) +
            ui(" 北京时间 · ") +
            chartSample.points +
            ui(" 根 K 线 · 提交绘图数据 ") +
            fmt(chartSample.ms, 2) +
            " ms · " +
            ui(chartSample.mode)
          : ui("本次页面会话尚无图表样本")}
      </div>
      <div className="detail-meta">
        {heap != null
          ? ui("JS 堆 ") +
            fmt(heap / 1048576, 1) +
            " MiB" +
            (startingHeap != null
              ? " · 相对打开工作台 " +
                fmt((heap - startingHeap) / 1048576, 1) +
                " MiB"
              : "")
          : ui("当前浏览器未提供 JS 堆采样")}
      </div>
    </details>
  );
}
