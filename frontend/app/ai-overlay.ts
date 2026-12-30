import { ui } from "./language";
import type { IChartApi, IPrimitivePaneRenderer, ISeriesPrimitive, UTCTimestamp } from "lightweight-charts";

export type TicketDraft = {
  symbol: string;
  side: "buy" | "sell";
  stop: string;
  take: string;
  limit: string | null;
};
type Kind =
  | "support"
  | "resistance"
  | "triangle"
  | "liquidity"
  | "order_block"
  | "breaker"
  | "structure"
  | "fvg";
export type Annotation = {
  kind: Kind;
  side: "bull" | "bear" | "buy" | "sell" | "neutral";
  low: number;
  high: number;
  start: number;
  end: number | null;
  state?: string;
  touches?: number;
  end_high?: number;
  end_low?: number;
};
export type ChartPlan = {
  symbol: string;
  frame: string;
  status: "ok" | "insufficient" | "stale";
  asof_ms: number;
  annotations: Annotation[];
  layers?: Kind[];
  close?: number | null;
  bars_used?: number;
  last_closed_ms?: number | null;
  recomputed?: boolean;
};

export const readingNotes: Record<Kind, string> = {
  support: "这里曾有买盘承接。先看回踩后能否收回区域上方。收盘跌破下沿、反抽未收回时，要重新判断。",
  resistance: "上涨曾在此遇阻。留意收盘能否站上上沿，随后回踩能否守住。上影线越过不等于突破。",
  triangle: "近期高点降低、低点抬高，波幅收窄。方向仍未确定。观察收盘是否越过边界，再看回踩。",
  liquidity: "水平线来自已经确认的局部高低点。影线越过后收回标记为已扫，无法据此看到真实止损挂单。",
  order_block: "突破前最近一根反向 K 线的高低区间。观察价格返回时是否有反应，无法证明存在机构挂单。",
  breaker: "原订单块被收盘价穿过后，转为反向观察的区间。再次反穿后移除。",
  structure: "BOS 表示收盘突破已确认的拐点。CHoCH 是与上次突破方向相反的变化，还需后续收盘验证。",
  fvg: "三根 K 线中首末影线没有重叠的区间。价格可能回访，回补远端边界后移除。",
};

export function annotationLabel(a: Annotation) {
  if (a.kind === "triangle") return ui("收敛三角形候选");
  if (a.kind === "support" || a.kind === "resistance")
    return (a.kind === "support" ? ui("支撑区") : ui("阻力区")) + " · " + a.touches + ui(" 个拐点");
  if (a.kind === "structure") return (a.side === "bull" ? ui("多头 ") : ui("空头 ")) + (a.state || "BOS");
  if (a.kind === "liquidity")
    return (a.side === "buy" ? ui("买方流动性") : ui("卖方流动性")) + (a.state === "swept" ? ui(" · 已扫") : "");
  return (
    (a.side === "bull" ? ui("看涨") : ui("看跌")) + ui({ order_block: "订单块", breaker: "突破块", fvg: " FVG" }[a.kind])
  );
}

export function overlay(
  chart: IChartApi,
  priceY: (p: number) => number | null,
  annotations: Annotation[],
  light: boolean,
): ISeriesPrimitive {
  const renderer: IPrimitivePaneRenderer = {
    draw(target) {
      target.useMediaCoordinateSpace(({ context: ctx, mediaSize: { width, height } }) => {
        const scale = chart.timeScale();
        const x = (ts: number) => scale.timeToCoordinate((ts / 1000) as UTCTimestamp);
        const visible = scale.getVisibleRange();
        if (!visible) return;
        ctx.save();
        const placed: Array<{ x: number; y: number; w: number }> = [];
        for (const a of annotations) {
          const top = priceY(a.high),
            bottom = priceY(a.low);
          if (top === null || bottom === null || bottom < 0 || top > height) continue;
          const start = x(a.start) ?? (a.start / 1000 < Number(visible.from) ? 0 : width);
          const end =
            a.end === null ? width : (x(a.end) ?? (a.end / 1000 < Number(visible.from) ? 0 : width));
          const left = Math.max(0, start),
            right = Math.min(width, end);
          if (right <= left) continue;
          const green = a.side === "bull" || a.side === "sell";
          const color = green ? (light ? "#147453" : "#60c3ac") : light ? "#a54159" : "#ed819a";
          ctx.fillStyle = color + "28";
          if (a.kind === "triangle" && a.end_high && a.end_low) {
            const h = priceY(a.end_high),
              l = priceY(a.end_low);
            if (h === null || l === null) continue;
            ctx.fillStyle = "#c18b2928";
            ctx.strokeStyle = "#c18b29";
            ctx.setLineDash([]);
            ctx.beginPath();
            ctx.moveTo(start, top);
            ctx.lineTo(end, h);
            ctx.lineTo(end, l);
            ctx.lineTo(start, bottom);
            ctx.closePath();
            ctx.fill();
            ctx.stroke();
          } else ctx.fillRect(left, top, right - left, Math.max(1, bottom - top));
          if (["support", "resistance", "triangle"].includes(a.kind)) {
            ctx.font = "bold 12px sans-serif";
            const label = annotationLabel(a),
              w = ctx.measureText(label).width + 10;
            ctx.fillStyle = a.kind === "triangle" ? "#986516" : color;
            // Leave room for the right axis labels of active reference lines.
            const tx = Math.max(1, Math.min(left, width - w - 72));
            const y = [top - 21, bottom + 2, top - 42, bottom + 23].find(
              (y) =>
                y >= 0 &&
                y + 19 <= height &&
                !placed.some((p) => Math.abs(y - p.y) < 20 && p.x < tx + w && tx < p.x + p.w),
            );
            if (y != null && w < width) {
              placed.push({ x: tx, y, w });
              ctx.fillRect(tx, y, w, 19);
              ctx.fillStyle = light || a.kind === "triangle" ? "white" : "#122034";
              ctx.fillText(label, tx + 5, y + 14);
            }
            if (a.kind === "triangle") continue;
            ctx.strokeStyle = color;
            ctx.strokeRect(left, top, right - left, Math.max(1, bottom - top));
            continue;
          }
          ctx.strokeStyle = color;
          ctx.setLineDash(a.kind === "liquidity" ? [4, 3] : []);
          ctx.beginPath();
          ctx.moveTo(left, top);
          ctx.lineTo(right, top);
          ctx.stroke();
        }
        ctx.restore();
      });
    },
  };
  const views = [{ zOrder: () => "bottom" as const, renderer: () => renderer }];
  return { paneViews: () => views };
}
