import type { IPrimitivePaneRenderer, ISeriesPrimitive, UTCTimestamp } from "lightweight-charts";
import type { AlertPlot } from "./price-alerts";

type Point = { ts: number; price: number };
export type Mark = { kind: "ray" | "fib" | "ellipse" | "arrow" | "measure" | "triangle" | "level" | "trend" | "zone" | "note"; start: Point; end?: Point; text?: string };
export type Protection = { stop: string; take: string };
export type Tool = Mark["kind"] | keyof Protection | "alert" | null;
export const MAX_MARKS = 64;

export function snapped(price: number | null, tick: number, digits: number) {
  if (price === null || !Number.isFinite(price) || !Number.isFinite(tick) || tick <= 0) return "";
  const steps = Math.round(price / tick);
  if (!Number.isSafeInteger(steps) || steps < 1) return "";
  const value = (steps * tick).toFixed(digits);
  return Number(value) > 0 ? value : "";
}

const isPoint = (p?: Point) => !!p && Number.isSafeInteger(p.ts) && p.ts > 0 &&
  Number.isFinite(p.price) && p.price > 0;

export function readMarks(raw: string | null): Mark[] {
  if (!raw) return [];
  const marks: Mark[] = JSON.parse(raw);
  if (!Array.isArray(marks)) return [];
  return marks.filter(m => m && isPoint(m.start) && (
    m.kind === "level" || (["trend","zone","ellipse","arrow","measure","triangle","ray","fib"].includes(m.kind) && isPoint(m.end)) ||
    (m.kind === "note" && typeof m.text === "string" && m.text.length > 0 && m.text.length <= 48)
  )).slice(-MAX_MARKS);
}

// Time/price anchors stay fixed through pan, zoom, resizes and prepended history.
export function markLayer(plot: AlertPlot, marks: Mark[], light: boolean) {
  let redraw = () => {};
  let preview: Mark | null = null;
  const color = light ? "#245ad7" : "#8ab1ff";
  const renderer: IPrimitivePaneRenderer = {
    draw(target) {
      target.useMediaCoordinateSpace(({ context: ctx, mediaSize: {width} }) => {
        const scale = plot.chart.timeScale();
        const x = (p: Point) => scale.timeToCoordinate((p.ts / 1000) as UTCTimestamp);
        const y = (p: Point) => plot.series.priceToCoordinate(p.price);
        const paint = (mark: Mark, draft: boolean) => {
          const x1 = x(mark.start);
          const y1 = y(mark.start);
          if (y1 == null || (x1 == null && mark.kind !== "level")) return;
          ctx.setLineDash(draft || mark.kind === "level" ? [5, 4] : []);
          ctx.lineWidth = draft ? 1 : 1.5;
          if (mark.kind === "level") {
            ctx.beginPath(); ctx.moveTo(0, y1); ctx.lineTo(width, y1); ctx.stroke();
            return;
          }
          if (x1 === null) return;
          if (mark.kind === "note" && mark.text) {
            const w = Math.min(ctx.measureText(mark.text).width + 14, 272);
            const left = Math.min(width - w, x1 + 4);
            ctx.fillStyle = light ? "#e6eeff" : "#173570";
            ctx.fillRect(left, y1 - 25, w, 22);
            ctx.fillStyle = light ? "#153e98" : "#d6e5ff";
            ctx.fillText(mark.text, left + 7, y1 - 9, w - 14);
          }
          if (mark.end) {
            const x2 = x(mark.end), y2 = y(mark.end);
            if (x2 === null || y2 === null) return;
            const dx=x2-x1, dy=y2-y1;
            ctx.fillStyle=color;
            if (mark.kind==="ellipse") {
              ctx.beginPath(); ctx.ellipse((x1+x2)/2,(y1+y2)/2,Math.abs(dx/2),Math.abs(dy/2),0,0,Math.PI*2);
              ctx.stroke(); ctx.fillStyle=color+"20"; ctx.fill();
            } else if (mark.kind==="triangle") {
              ctx.beginPath(); ctx.moveTo(x1,y1); ctx.lineTo(x1,y2); ctx.lineTo(x2,(y1+y2)/2);
              ctx.closePath(); ctx.stroke(); ctx.fillStyle=color+"18"; ctx.fill();
            } else if (mark.kind==="fib") {
              for(const f of [0,.236,.382,.5,.618,.786,1]){
                const y=y2-dy*f;
                ctx.beginPath();ctx.moveTo(x1,y);ctx.lineTo(x2,y);ctx.stroke();
                const price=mark.end.price+(mark.start.price-mark.end.price)*f;
                ctx.fillText(Math.round(f*1000)/10+"%  "+Number(price.toPrecision(7)),Math.min(x1,x2)+3,y-3);
              }
            } else if (mark.kind==="ray" && dx) {
              const end=dx>0 ? width : 0;
              ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(end,y1+dy*(end-x1)/dx);ctx.stroke();
            } else if (mark.kind === "zone") {
              ctx.fillStyle = color + "20";
              ctx.fillRect(x1, y1, x2 - x1, y2 - y1);
              ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
            } else {
              ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
              if(mark.kind==="arrow"){
                const angle=Math.atan2(dy,dx);
                ctx.beginPath();ctx.moveTo(x2,y2);
                for(const a of [angle-.45,angle+.45])ctx.lineTo(x2-12*Math.cos(a),y2-12*Math.sin(a));
                ctx.closePath();ctx.fill();
              } else if(mark.kind==="measure"){
                const pct=100*(mark.end.price/mark.start.price-1);
                ctx.fillText((pct>0?"+":"")+pct.toFixed(2)+"%  "+Math.abs(mark.end.ts-mark.start.ts)/1000+"s",
                  Math.min(width-118,Math.max(0,x2)),y2-9);
              }
            }
          }
          ctx.fillStyle = color;
          ctx.beginPath(); ctx.arc(x1, y1, 3, 0, Math.PI * 2); ctx.fill();
        };
        ctx.save();
        ctx.font = '13px "PingFang SC", "Microsoft YaHei", sans-serif';
        ctx.strokeStyle = color;
        for (const m of marks) paint(m, false);
        if (preview) paint(preview, true);
        ctx.restore();
      });
    },
  };
  const views = [{ zOrder: () => "top" as const, renderer: () => renderer }];
  const primitive: ISeriesPrimitive = {
    paneViews: () => views,
    attached: p => { redraw = p.requestUpdate; },
  };
  return { primitive, preview: (m: Mark | null) => { preview = m; redraw(); } };
}
