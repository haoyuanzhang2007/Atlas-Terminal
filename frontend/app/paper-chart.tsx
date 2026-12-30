"use client";

import { ui } from "./language";
import { useState } from "react";

type Bar = {
  time: string;
  o: number;
  h: number;
  l: number;
  c: number;
  vol: number;
};
export type Tracks = Record<string, (Bar | null)[]>;
const format = (n: number) =>
  n.toLocaleString("en-US", { maximumSignificantDigits: 7 });

export function PaperChart({
  track,
  symbol,
  legacy,
}: {
  track: (Bar | null)[] | undefined;
  symbol: string;
  legacy: boolean;
}) {
  const [focus, setFocus] = useState<number | null>(null);
  if (!track?.length) return null;
  const valid = track.filter((b): b is Bar => !!b);
  if (!valid.length) return <small>{ui("未保留截稿前的完整 5 分钟线。")}</small>;
  const high = Math.max(...valid.map((b) => b.h)),
    low = Math.min(...valid.map((b) => b.l));
  const span = high - low || Math.max(Math.abs(high) * 0.001, 1e-9);
  const top = high === low ? high + span / 2 : high;
  const volume = Math.max(...valid.map((b) => b.vol), 1);
  const dx = 291 / track.length,
    y = (price: number) => 9 + ((top - price) * 86) / span;
  const last = track.lastIndexOf(valid[valid.length - 1]);
  const index = focus ?? last;
  const selected = track[index];
  const nav = (n: number) =>
    setFocus(Math.max(0, Math.min(track.length - 1, n)));
  return (
    <figure className="paper-chart">
      <figcaption>
        <b>{ui("截稿前 3 小时")}</b>
        <span>
          {ui("5 分钟")}　{valid.length}/{track.length} {ui("根")}
        </span>
      </figcaption>
      <svg
        viewBox="0 0 360 137"
        role="slider"
        tabIndex={0}
        aria-label={symbol + ui(" 历史分时，左右键选取 5 分钟 K 线")}
        aria-valuemin={1}
        aria-valuemax={track.length}
        aria-valuenow={index + 1}
        aria-valuetext={
          selected
            ? selected.time + ui(" ET 收盘 ") + ui(format(selected.c))
            : ui("缺少完整数据")
        }
        onPointerMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          nav(
            Math.floor((((e.clientX - rect.left) / rect.width) * 360 - 3) / dx),
          );
        }}
        onPointerLeave={() => setFocus(null)}
        onBlur={() => setFocus(null)}
        onKeyDown={(e) => {
          if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
            e.preventDefault();
            e.stopPropagation();
            nav(
              e.key === "Home"
                ? 0
                : e.key === "End"
                  ? track.length - 1
                  : index + (e.key === "ArrowLeft" ? -1 : 1),
            );
          }
        }}
      >
        {[0, 0.5, 1].map((frac) => (
          <g key={frac}>
            <line
              x1={3}
              x2={294}
              y1={9 + frac * 86}
              y2={9 + frac * 86}
              stroke="var(--line)"
              strokeDasharray="3 3"
            />
            <text x={358} y={12 + frac * 86} textAnchor="end">
              {ui(format(top - frac * span))}
            </text>
          </g>
        ))}
        {track.map((b, i) => {
          const x = 3 + (i + 0.5) * dx;
          if (!b)
            return (
              <rect
                key={i}
                x={x - dx * 0.5}
                y={5}
                width={dx}
                height={118}
                fill="var(--soft)"
              />
            );
          const color = b.c >= b.o ? "var(--up)" : "var(--down)";
          return (
            <g key={i} fill={color}>
              <line x1={x} x2={x} y1={y(b.h)} y2={y(b.l)} stroke={color} />
              <rect
                x={x - dx * 0.32}
                y={Math.min(y(b.o), y(b.c))}
                width={dx * 0.64}
                height={Math.max(0.8, Math.abs(y(b.c) - y(b.o)))}
              />
              <rect
                x={x - dx * 0.32}
                y={121 - (20 * b.vol) / volume}
                width={dx * 0.64}
                height={(20 * b.vol) / volume}
                opacity={0.66}
              />
              {i % 9 === 0 && (
                <text x={i ? x - 11 : 3} y={134}>
                  {b.time.slice(-5)}
                </text>
              )}
            </g>
          );
        })}
        {focus != null && (
          <line
            x1={3 + (index + 0.5) * dx}
            x2={3 + (index + 0.5) * dx}
            y1="1"
            y2="122"
            stroke="var(--accent)"
            strokeDasharray="3 2"
          />
        )}
        <text x={358} y={134} textAnchor="end">
          ET
        </text>
      </svg>
      <div>
        {selected ? (
          <>
            <b>{selected.time.slice(-5)} ET</b>
            <span>{ui("开")} {ui(format(selected.o))}</span>
            <span>{ui("高")} {ui(format(selected.h))}</span>
            <span>{ui("低")} {ui(format(selected.l))}</span>
            <span>{ui("收")} {ui(format(selected.c))}</span>
            <span>{ui("量")} {ui(format(selected.vol))} {ui("基础单位")}</span>
          </>
        ) : (
          "缺少完整的 5 分钟数据"
        )}
      </div>
      {legacy && <small>{ui("按截稿前已收录的分钟线还原，空缺保留。")}</small>}
    </figure>
  );
}
