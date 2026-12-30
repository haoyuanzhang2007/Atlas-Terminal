"use client";
import { ui, useLanguage } from "./language";
import { useEffect, useMemo, useRef, useState } from "react";
import { useFeed } from "./data";
import { beijingDateTime } from "./time";
import { fmt } from "./types";

type Cell = [band: number, long: number, short: number];
type Column = { mark: number; cells: Cell[] };
type Heatmap = {
  symbol: string;
  start: number;
  end: number;
  observed: number;
  last_minute: number | null;
  stride_minutes: number;
  price_bands: number;
  low: number | null;
  high: number | null;
  columns: (Column | null)[];
  leverage: number[];
  maintenance: number;
};
type Grid = Heatmap & { low: number; high: number };
type Cursor = { x: number; y: number };
const colors = ["#25314c", "#334c73", "#326f88", "#368d8a", "#5da67c", "#98c578", "#d9d673", "#ffdf78"];
const time = (ms: number) => beijingDateTime(ms).slice(11);

function HeatPlot({ grid, digits }: { grid: Grid; digits: number }) {
  const [zoom, setZoom] = useState(0.055);
  const [side, setSide] = useState(0);
  const span = (grid.high - grid.low) / grid.price_bands;
  const mid = grid.columns.filter((c) => c != null).at(-1)?.mark ?? (grid.low + grid.high) / 2;
  const first = zoom ? Math.max(0, Math.floor((mid * (1 - zoom) - grid.low) / span)) : 0;
  const last = zoom
    ? Math.min(grid.price_bands, Math.ceil((mid * (1 + zoom) - grid.low) / span))
    : grid.price_bands;
  const bands = last - first,
    low = grid.low + first * span,
    high = grid.low + last * span;
  const columns = useMemo(
    () =>
      grid.columns.map(
        (col) =>
          col && {
            mark: col.mark,
            cells: col.cells
              .filter(([i]) => i >= first && i < last)
              .map(([i, l, s]): Cell => [i - first, side === 2 ? 0 : l, side === 1 ? 0 : s]),
          },
      ),
    [grid.columns, first, last, side],
  );
  const canvas = useRef<HTMLCanvasElement>(null);
  const [cursor, setCursor] = useState<Cursor | null>(null);
  const bandHeight = (high - low) / bands;
  const bandText = (index: number) =>
    fmt(low + index * bandHeight, digits) + "–" + fmt(low + (index + 1) * bandHeight, digits);
  const index = Math.min(cursor?.x ?? columns.length - 1, columns.length - 1);
  const current = columns[index];
  const end = grid.start + (index + 1) * grid.stride_minutes * 60_000;
  const selected = current?.cells.find(([band]) => band === cursor?.y);
  function strongest(side: 1 | 2) {
    const best = current?.cells.reduce<Cell | undefined>(
      (peak, cell) => (cell[side] > (peak?.[side] || 0) ? cell : peak),
      undefined,
    );
    return best ? bandText(best[0]) : "—";
  }
  const locale = useLanguage();
  useEffect(() => {
    const node = canvas.current;
    if (!node) return;
    function draw() {
      if (!node) return;
      const w = node.clientWidth,
        h = node.clientHeight;
      if (!w || !h) return;
      const scale = window.devicePixelRatio || 1;
      node.width = Math.round(w * scale);
      node.height = Math.round(h * scale);
      const ctx = node.getContext("2d");
      if (!ctx) return;
      ctx.scale(node.width / w, node.height / h);
      const dx = w / columns.length,
        dy = h / bands;
      const priceY = (price: number) => (h * (high - price)) / (high - low);
      ctx.fillStyle = "#111827";
      ctx.fillRect(0, 0, w, h);
      columns.forEach((col, i) => {
        if (!col) {
          ctx.fillStyle = "#343942";
          ctx.fillRect(i * dx, 0, dx + 0.4, h);
          return;
        }
        for (const [band, long, short] of col.cells) {
          if (!(long + short)) continue;
          const strength = Math.sqrt((long + short) / 100);
          ctx.fillStyle = colors[Math.min(7, Math.max(1, Math.round(strength * 7)))];
          ctx.fillRect(i * dx, (bands - 1 - band) * dy, dx + 0.4, dy + 0.4);
        }
      });
      ctx.strokeStyle = "#ffffff20";
      ctx.beginPath();
      for (let i = 1; i < 4; i++) {
        ctx.moveTo(0, (h * i) / 4);
        ctx.lineTo(w, (h * i) / 4);
      }
      ctx.stroke();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      columns.forEach((col, i) => {
        if (!col) return;
        const x = (i + 0.5) * dx,
          y = priceY(col.mark);
        if (!columns[i - 1]) ctx.moveTo(x - dx / 2, y);
        ctx.lineTo(x, y);
      });
      ctx.stroke();
      const latest = columns.at(-1);
      if (latest) {
        ctx.font = "bold 12px sans-serif";
        const peaks = [1, 2].map((k) =>
          latest.cells.reduce<Cell | undefined>(
            (best, cell) => (cell[k] > (best?.[k] || 0) ? cell : best),
            undefined,
          ),
        );
        let lastY = -30;
        peaks
          .map((cell, i) => ({ cell, i }))
          .filter((p) => !!p.cell)
          .sort((a, b) => b.cell![0] - a.cell![0])
          .forEach(({ cell, i }, rank, arr) => {
            const band = cell![0];
            const wanted = (bands - band - 0.5) * dy;
            const y = Math.min(h - 10 - (arr.length - 1 - rank) * 21, Math.max(lastY + 21, 10, wanted));
            lastY = y;
            const title = (i === 0 ? ui("多 ") : ui("空 ")) + fmt(low + (band + 0.5) * bandHeight, digits);
            const width = ctx.measureText(title).width + 15;
            ctx.fillStyle = "#071122ed";
            ctx.fillRect(w - width, y - 10, width, 20);
            ctx.fillStyle = i === 0 ? "#66e0cb" : "#ffc27a";
            ctx.fillText(title, w - width + 7, y + 4);
          });
      }
    }
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(node);
    return () => observer.disconnect();
  }, [low, high, columns, bands, bandHeight, digits, locale]);

  return (
    <>
      <div className="bar-periods">
        {[ui("多空"), ui("多头"), ui("空头")].map((name, i) => (
          <button
            key={name}
            className={i === side ? "on" : ""}
            aria-pressed={i === side}
            onClick={() => setSide(i)}
          >
            {ui(name)}
          </button>
        ))}
        <span className="heat-separator" />
        {[0.025, 0.055, 0].map((n) => (
          <button
            key={n}
            className={zoom === n ? "on" : ""}
            aria-pressed={zoom === n}
            onClick={() => {
              setCursor(null);
              setZoom(n);
            }}
          >
            {n ? ui("近价 ±") + n * 100 + "%" : ui("全幅")}
          </button>
        ))}
      </div>
      <div className="heat-metrics">
        <div>
          <small>{ui("标记价 · USDT")}</small>
          <b>{fmt(current?.mark, digits)}</b>
        </div>
        <div>
          <small>{ui("多头最热价带 · USDT")}</small>
          <b>{ui(strongest(1))}</b>
        </div>
        <div>
          <small>{ui("空头最热价带 · USDT")}</small>
          <b>{ui(strongest(2))}</b>
        </div>
      </div>
      <div className="heat-figure">
        <div className="heat-price-axis" aria-hidden="true">
          {[4, 3, 2, 1, 0].map((n) => (
            <span key={n}>{fmt(low + ((high - low) * n) / 4, digits)}</span>
          ))}
        </div>
        <div className="heat-view">
          <canvas
            ref={canvas}
            tabIndex={0}
            role="img"
            aria-label={
              grid.symbol + ui(" 估算清算热力图，横轴为北京时间，纵轴为 USDT 价格，方向键查看时刻和价带")
            }
            onPointerMove={(e) => {
              const r = e.currentTarget.getBoundingClientRect();
              const x = Math.max(
                0,
                Math.min(columns.length - 1, Math.floor(((e.clientX - r.left) / r.width) * columns.length)),
              );
              const y = Math.max(
                0,
                Math.min(bands - 1, bands - 1 - Math.floor(((e.clientY - r.top) / r.height) * bands)),
              );
              setCursor((old) => (old?.x === x && old.y === y ? old : { x, y }));
            }}
            onPointerLeave={() => setCursor(null)}
            onBlur={() => setCursor(null)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                setCursor(null);
                return;
              }
              if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
              e.preventDefault();
              const y =
                cursor?.y ??
                Math.max(
                  0,
                  Math.min(bands - 1, Math.floor(((current?.mark ?? (high + low) / 2) - low) / bandHeight)),
                );
              setCursor({
                x: Math.max(
                  0,
                  Math.min(
                    columns.length - 1,
                    index + Number(e.key === "ArrowRight") - Number(e.key === "ArrowLeft"),
                  ),
                ),
                y: Math.max(
                  0,
                  Math.min(bands - 1, y + Number(e.key === "ArrowUp") - Number(e.key === "ArrowDown")),
                ),
              });
            }}
          />
          {cursor && (
            <>
              <i
                className="heat-vertical"
                style={{ left: (100 * (cursor.x + 0.5)) / columns.length + "%" }}
              />
              <i className="heat-horizontal" style={{ bottom: (100 * (cursor.y + 0.5)) / bands + "%" }} />
              <div
                aria-hidden="true"
                className="heat-tooltip"
                style={{
                  ...(cursor.x / columns.length < 0.5 ? { right: 12 } : { left: 12 }),
                  ...(cursor.y / bands < 0.5 ? { top: 12 } : { bottom: 12 }),
                }}
              >
                <b>
                  {ui(time(end))} {ui("北京时间")}　{ui(bandText(cursor.y))}
                </b>
                {current ? (
                  <>
                    <span>
                      {ui("距标记价")} {fmt(((low + (cursor.y + 0.5) * bandHeight) / current.mark - 1) * 100, 2)}%
                    </span>
                    <span>
                      {ui("多头热度")} {fmt(selected?.[1] ?? 0, 1)}　{ui("空头热度")} {fmt(selected?.[2] ?? 0, 1)}
                    </span>
                  </>
                ) : (
                  <span>{ui("本列数据缺失")}</span>
                )}
              </div>
            </>
          )}
        </div>
        <div className="heat-time-axis" aria-hidden="true">
          {[0, 1, 2, 3, 4].map((n) => (
            <span key={n}>{ui(time(grid.start + ((grid.end - grid.start) * n) / 4))}</span>
          ))}
        </div>
      </div>
      <div className="heat-readout" aria-live="polite">
        <span>{beijingDateTime(end)} {ui("北京时间")}</span>
        {!current ? (
          <b>{ui("本列数据缺失")}</b>
        ) : cursor ? (
          <>
            <span>{ui(bandText(cursor.y))} USDT</span>
            <span>{ui("多头热度")} {fmt(selected?.[1] ?? 0, 1)}</span>
            <span>{ui("空头热度")} {fmt(selected?.[2] ?? 0, 1)}</span>
          </>
        ) : (
          <span>{ui("移动鼠标或使用方向键查看价带")}</span>
        )}
      </div>
    </>
  );
}

export function LiquidationHeatmap({
  symbol,
  digits,
  anchor,
}: {
  symbol: string;
  digits: number;
  anchor: number | null;
}) {
  const [window, setWindow] = useState("1h");
  const query = new URLSearchParams({ symbol, window, ...(anchor ? { at: String(anchor) } : {}) });
  const { value: data, error } = useFeed<Heatmap>("market/liquidation-heatmap?" + query, 60_000);
  const hasColumns = data?.columns.some((col) => col !== null);
  return (
    <section className="liquidation-study" aria-label={ui("清算热力图")}>
      <header>
        <div>
          <strong>{ui("潜在清算价带")}</strong>
          <small>{ui("Binance 永续 · 逐仓模型估算")}</small>
        </div>
        <div className="bar-periods" role="group" aria-label={ui("热力图时间范围")}>
          {[
            ["15m", ui("15分")],
            ["30m", ui("30分")],
            ["1h", ui("1小时")],
            ["2h", ui("2小时")],
            ["6h", ui("6小时")],
            ["24h", ui("24小时")],
          ].map(([w, name]) => (
            <button
              key={w}
              className={w === window ? "on" : ""}
              aria-pressed={w === window}
              onClick={() => setWindow(w)}
            >
              {ui(name)}
            </button>
          ))}
        </div>
      </header>
      {anchor && <small>{ui("历史截止")}　{beijingDateTime(anchor)} {ui("北京时间")}</small>}
      {error && (
        <p role="status">
          {ui(error)}
          {data && ui(" · 显示上次成功读取的窗口")}
        </p>
      )}
      {hasColumns && data?.low != null && data.high != null ? (
        <>
          <HeatPlot
            key={symbol + window + anchor}
            grid={{ ...data, low: data.low, high: data.high }}
            digits={digits}
          />
          {!data.columns.some((col) => col && col.cells.length > 0) && (
            <small>{ui("窗口内没有形成可显示的清算价带")}</small>
          )}
          <div className="heat-key">
            <span>{ui("相对热度")}</span>
            <span>{ui("低")}</span>
            <i />
            <span>{ui("高")}</span>
            <span className="heat-mark">{ui("标记价")}</span>
            <span className="heat-gap">{ui("缺样")}</span>
          </div>
        </>
      ) : (
        !error && (
          <p className="empty" role="status">
            {data ? ui("此窗口缺少连续的标记价与未平仓量样本") : ui("正在读取清算热力图…")}
          </p>
        )
      )}
      {data && (
        <small>
          {ui("配对样本")} {data.observed} / {(data.end - data.start) / 60_000} {ui("分钟")}
          {data.last_minute != null && ui("　最近样本 ") + beijingDateTime(data.last_minute) + ui(" 北京时间")}
          {data.last_minute != null && data.last_minute < data.end - 60_000 && ui(" · 窗口末端缺样")}
        </small>
      )}
      <details>
        <summary>{ui("估算方法")}</summary>
        <p>
          {ui("以分钟标记价近似开仓价，将新增未平仓量在多空两侧各按")}
          {ui(data?.leverage.join(" / ") ?? "10 / 25 / 50")} {ui("倍杠杆等权分摊，假设维持保证金率")}
          {fmt((data?.maintenance ?? 0.005) * 100, 1)}{ui("%。减仓时按比例缩减，标记价触及的模型价位移除。 模型从窗口起点累计，缺样后重新累计。每列显示时段末的估算，最热单元格为 100。 平方根色阶增强低热度价带，近价模式只展示窗口末标记价附近。实际强平还取决于账户保证金、费率和仓位档位，图中没有逐笔强平成交金额。")}
        </p>
      </details>
    </section>
  );
}
