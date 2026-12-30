"use client";
import { ui } from "./language";
import { useEffect, useRef, useState } from "react";
import { compact, useFeed } from "./data";
import { fmt, type Series } from "./types";
import { beijingDateTime, labelTime } from "./time";

import { ZoomIn, ZoomOut } from "lucide-react";
import { bucket, chartTime, channels, type Entry } from "./move-buckets";

type PlotProps = {
  symbol: string;
  hours: number;
  minutes: number;
  revision: number;
  at: number;
  bins: Map<number, Entry[]>;
  peak: number | null;
  focus: number | null;
  selected?: Entry;
  focusOn: (ts: number | null) => void;
  digits: number;
};
export default function MoveChart({
  symbol,
  hours,
  minutes,
  revision,
  at,
  bins,
  peak,
  focus: chosen,
  selected,
  focusOn,
  digits,
}: PlotProps) {
  const step = minutes * 60000,
    total = (hours * 60) / minutes + 1;
  const { value, error } = useFeed<Series>(
    "market/candles?instrument_id=binance:" +
      symbol +
      "&timeframe=" +
      minutes +
      "m&limit=" +
      (total + 2) +
      "&_refresh=" +
      revision,
    5000,
  );
  const box = useRef<HTMLDivElement>(null);
  const [{ w, h }, size] = useState({ w: 0, h: 0 });
  const [hover, point] = useState<number | null>(null);
  useEffect(() => {
    const observer = new ResizeObserver(([{ contentRect: r }]) =>
      size({ w: Math.floor(r.width), h: Math.floor(r.height) }),
    );
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, []);
  const latest = bucket(at, step),
    begin = latest - (total - 1) * step;
  const slots = chosen === null ? total : 17;
  const start =
      chosen === null
        ? begin
        : Math.max(
            begin,
            Math.min(chosen - 8 * step, latest - (slots - 1) * step),
          ),
    end = start + (slots - 1) * step;
  const bars = value?.bars.filter((b) => b.ts >= start && b.ts <= end) || [];
  const last = bars.at(-1);
  const anchor = selected ? bucket(chartTime(selected), step) : chosen;
  const cursor =
    hover !== null && hover >= start && hover <= end ? hover : null;
  const focus = cursor ?? anchor ?? last?.ts;
  const visible = [...bins]
    .filter(([ts]) => ts >= start && ts <= end)
    .sort(([a], [b]) => a - b);
  const highest = Math.max(1, ...visible.map(([, rows]) => rows.length));
  const highlight =
    cursor !== null && bins.has(cursor) ? cursor : (anchor ?? peak);
  const breakdown = (rows: Entry[]) =>
    Array.from(new Set(rows.map((r) => r.kind)))
      .map((k) => channels[k] + " " + rows.filter((r) => r.kind === k).length)
      .join(" · ");
  const select = (ts: number | null) => {
    point(null);
    focusOn(ts);
  };
  const guide = chosen === null ? last : bars.find((b) => b.ts === chosen);
  const active = bars.find((b) => b.ts === focus);
  const max = Math.max(...bars.map((b) => b.h)),
    min = Math.min(...bars.map((b) => b.l));
  const range = max - min || Math.pow(10, -digits) * 10;
  const vol = Math.max(...bars.map((b) => b.vol), 1);
  const right = w - 92,
    pad = Math.max(21, right / (2 * slots)),
    dx = (right - 2 * pad) / (slots - 1),
    bw = Math.max(2, dx * 0.62);
  const axis = h - 25,
    strip = Math.min(100, Math.max(59, Math.floor(h * 0.2))),
    baseline = axis - strip,
    top = 18,
    bottom = baseline - Math.round(h * 0.14) - 12;
  const x = (ts: number) => pad + ((ts - start) / step) * dx;
  const y = (price: number) => top + ((max - price) / range) * (bottom - top);
  const tone = (up: boolean) => (up ? "var(--up)" : "var(--down)");
  const ticks = Math.max(2, Math.min(6, Math.floor((bottom - top) / 46)));
  const stride = Math.ceil((slots - 1) / Math.max(3, Math.floor(right / 106)));
  return (
    <div className="mv-plot">
      <div className="mv-insight">
        <b>{minutes} {ui("分钟 K 线")}</b>
        {chosen !== null && (
          <small>
            {ui("放大回看 ·")} {labelTime(chosen).slice(0, 5)}{" "}
            {guide?.closed ? ui("收盘价") : ui("价格")}
          </small>
        )}
        {chosen !== null ? (
          <button onClick={() => select(null)}>
            <ZoomOut size={15} />
            {ui("还原全图")}
          </button>
        ) : (
          peak !== null && (
            <button onClick={() => select(peak)}>
              <ZoomIn size={15} />
              {ui("放大峰值 ·")} {labelTime(peak).slice(0, 5)} ·{" "}
              {bins.get(peak)!.length} {ui("条")}
            </button>
          )
        )}
        {error && <strong role="alert">{ui("行情刷新失败")}</strong>}
      </div>
      <div className="mv-ohlc">
        <span>{focus ? beijingDateTime(focus).slice(5) : "—"} {ui("北京")}</span>
        {active ? (
          <>
            <span>{ui("开")} {fmt(active.o, digits)}</span>
            <span>{ui("高")} {fmt(active.h, digits)}</span>
            <span>{ui("低")} {fmt(active.l, digits)}</span>
            <span style={{ color: tone(active.c >= active.o) }}>
              {ui("收")} {fmt(active.c, digits)}
            </span>
            <span>{ui("量")} {compact(active.vol)}</span>
            {!active.closed && <span>{ui("未收线")}</span>}
          </>
        ) : (
          value && <span>{ui("该时段无 K 线")}</span>
        )}
      </div>
      <div ref={box} className="mv-canvas" onMouseLeave={() => point(null)}>
        {!last ? (
          <div className="mv-empty">
            {value
              ? ui("本时段暂无 K 线")
              : error
                ? ui("行情连接中断，正在重试")
                : ui("正在加载 K 线")}
          </div>
        ) : (
          w > 200 &&
          h > 145 && (
            <>
              <svg
                width={w}
                height={h}
                aria-label={ui(symbol + " " + minutes) + ui(" 分钟 K 线和成交量")}
                role="img"
                onMouseMove={(e) => {
                  const index = Math.round(
                    (e.clientX -
                      e.currentTarget.getBoundingClientRect().left -
                      pad) /
                      dx,
                  );
                  point(
                    index < 0 || index >= slots ? null : start + index * step,
                  );
                }}
                onClick={() => {
                  if (cursor !== null && bins.has(cursor)) select(cursor);
                }}
              >
                {Array.from({ length: ticks + 1 }, (_, i) => {
                  const price = max - (range * i) / ticks;
                  return (
                    <g key={i}>
                      <path
                        d={`M0 ${y(price)}H${right}`}
                        stroke="var(--line)"
                        strokeDasharray="3 4"
                      />
                      {(!guide || Math.abs(y(price) - y(guide.c)) > 18) && (
                        <text x={right + 9} y={y(price) + 4}>
                          {fmt(price, digits)}
                        </text>
                      )}
                    </g>
                  );
                })}
                {Array.from({ length: slots }, (_, i) => start + i * step)
                  .filter((ts, i) => i % stride === 0 && i < slots - 2)
                  .map((ts) => (
                    <g key={ts}>
                      <path
                        d={`M${x(ts)} 4V${axis}`}
                        stroke="var(--line)"
                        opacity=".55"
                      />
                      <text x={x(ts)} y={h - 5} textAnchor="middle">
                        {labelTime(ts).slice(0, 5)}
                      </text>
                    </g>
                  ))}
                <path
                  d={`M0 ${baseline}H${right}V4`}
                  fill="none"
                  stroke="var(--line)"
                />
                <text x={right + 9} y={baseline - 6}>
                  {ui("成交量")}
                </text>
                {anchor !== null && (
                  <rect
                    x={x(anchor) - dx * 0.5}
                    y="4"
                    width={dx}
                    height={axis - 4}
                    fill="var(--accent)"
                    opacity=".11"
                  />
                )}
                {bars.map((b) => {
                  const color = tone(b.c >= b.o),
                    height = (b.vol / vol) * (baseline - bottom - 13);
                  return (
                    <g key={b.ts} fill={color}>
                      <path
                        stroke={color}
                        strokeWidth="1.25"
                        d={`M${x(b.ts)} ${y(b.h)}V${y(b.l)}`}
                      />
                      <rect
                        x={x(b.ts) - bw / 2}
                        y={y(Math.max(b.o, b.c))}
                        width={bw}
                        height={Math.max(1.3, Math.abs(y(b.o) - y(b.c)))}
                      />
                      <rect
                        x={x(b.ts) - bw / 2}
                        y={baseline - height}
                        width={bw}
                        height={height}
                        opacity=".44"
                      />
                    </g>
                  );
                })}
                <path
                  d={`M0 ${axis}H${right}V${baseline}`}
                  stroke="var(--line)"
                  fill="none"
                />
                <text x={right + 9} y={axis - 7}>
                  {ui("异动数")}
                </text>
                {highlight !== null &&
                  bins.has(highlight) &&
                  highlight >= start &&
                  highlight <= end && (
                    <text
                      x={x(highlight)}
                      y={baseline + 16}
                      textAnchor="middle"
                      fill="var(--accent)"
                      fontWeight="700"
                    >
                      {bins.get(highlight)!.length}
                    </text>
                  )}
                {guide && (
                  <g fill={tone(guide.c >= guide.o)}>
                    <path
                      d={`M0 ${y(guide.c)}H${right}`}
                      stroke={tone(guide.c >= guide.o)}
                      strokeDasharray="4 4"
                      opacity=".7"
                    />
                    <rect
                      x={right}
                      y={y(guide.c) - 10}
                      width="92"
                      height="20"
                      rx="3"
                    />
                    <text
                      x={right + 46}
                      y={y(guide.c) + 4}
                      textAnchor="middle"
                      fill="var(--paper)"
                    >
                      {fmt(guide.c, digits)}
                    </text>
                  </g>
                )}
                {cursor !== null && (
                  <path
                    d={`M${x(cursor)} 4V${axis}`}
                    stroke="var(--ink)"
                    strokeDasharray="4 3"
                  />
                )}
              </svg>
              {visible.map(([ts, rows]) => {
                const title =
                  labelTime(ts).slice(0, 5) + " · " + breakdown(rows);
                const kinds = [...new Set(rows.map((e) => e.kind))];
                return (
                  <button
                    key={ts}
                    className="mv-bin"
                    aria-label={title + ui("，放大查看")}
                    aria-pressed={chosen === ts}
                    style={{
                      left: x(ts),
                      top: baseline,
                      width: dx,
                      height: strip,
                    }}
                    onMouseEnter={() => point(ts)}
                    onFocus={() => point(ts)}
                    onBlur={() => point(null)}
                    onClick={() => select(ts)}
                  >
                    <span
                      style={{
                        height: Math.max(
                          5,
                          ((strip - 24) * rows.length) / highest,
                        ),
                        width: Math.min(32, bw),
                      }}
                    >
                      {kinds.map((k) => (
                        <i
                          key={k}
                          data-kind={k}
                          style={{
                            flexGrow: rows.filter((r) => r.kind === k).length,
                          }}
                        />
                      ))}
                    </span>
                  </button>
                );
              })}
              {cursor !== null && bins.has(cursor) && (
                <div
                  className="mv-tip"
                  style={{
                    bottom: strip + 30,
                    left: Math.max(0, Math.min(right - 220, x(cursor) - 104)),
                  }}
                >
                  {labelTime(cursor).slice(0, 5)}　
                  {ui(breakdown(bins.get(cursor)!))}
                </div>
              )}
            </>
          )
        )}
      </div>
      <small className="mv-hint">
        {chosen === null
          ? ui("点击异动柱，放大对应 K 线并查看明细")
          : ui("已放大至 17 根 K 线，可点击其他异动柱切换")}{" "}
        {ui("· 北京时间")}
      </small>
    </div>
  );
}
