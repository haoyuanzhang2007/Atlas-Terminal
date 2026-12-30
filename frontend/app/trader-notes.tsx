"use client";
import { ui } from "./language";
import { ArrowUpRight } from "lucide-react";
import { type EventItem, type TraderNote, base } from "./types";

const types: Record<string, string> = {
  position: "仓位动态",
  market_analysis: "交易观点",
  promotion: "推广",
  noise: "日常",
};

export function tradeType(event: EventItem) {
  return event.source === "X" && types[event.ai?.category || ""] || "";
}

function sideLabel(row: TraderNote) {
  if (row.side === "未说明") return "";
  return (row.action === "已平仓" ? "原" : "") + row.side;
}

export function positionLabel(event: EventItem, symbol: string) {
  const items = event.ai?.observations?.filter(note => note.symbol === symbol) || [];
  const sides = [...new Set(items.map(sideLabel).filter(Boolean))];
  if (sides.length > 1) return sides.length === 2 ? sides.join(" / ") : "多条记录";
  if (!items.length) return "";
  return items.length === 1 ? [items[0].action, sides[0]].filter(Boolean).join(" ") : sides[0] || items.length + " 条";
}

export function TraderNotes({ event, jump }: { event: EventItem; jump: (s: string, time: number) => void }) {
  const rows = event.ai?.observations;
  if (event.source !== "X" || !rows?.length) return null;
  return (
    <section aria-label={ui("交易员动态明细")} className="trader-notes">
      <header>
        <strong>{ui("交易记录")}</strong>
        <small>{ui("按原帖整理 · 展开核对依据")}</small>
      </header>
      {rows.map((row, index) => (
        <div key={index}>
          {row.symbol ? (
            <button
              title={ui("在发布时间查看 ") + row.symbol + ui(" K 线")}
              onClick={() => jump(row.symbol, event.published)}
            >
              {base(row.symbol)} <ArrowUpRight size={13} />
            </button>
          ) : <b title={ui("没有匹配的可用合约")}>{ui(row.instrument)}</b>}
          <details>
            <summary>
              <span>{row.actor}</span>
              <strong>{ui(row.action)} {ui(sideLabel(row))}</strong>
              <small>{row.source}</small>
            </summary>
            <p>{row.evidence}</p>
          </details>
        </div>
      ))}
      <footer>{ui("多空表示当事人的仓位或观点。单张持仓截图只反映截图时点。")}</footer>
    </section>
  );
}
