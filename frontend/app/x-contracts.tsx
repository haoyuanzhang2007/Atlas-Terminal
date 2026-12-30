"use client";

import { ui } from "./language";
import { ArrowUpRight } from "lucide-react";
import { symbols } from "./instruments";
import { base, type EventItem } from "./types";
import "./x-contracts.css";

// Navigation is independent of market direction. Keep the original model
// findings intact, including a deliberate empty set of attributed contracts.
export function eventContracts(event: EventItem) {
  const direct = event.source === "X" ? Object.keys(event.x_refs || {}) : [];
  return [
    ...new Set([...direct, ...Object.keys(event.ai?.links || {})]),
  ].filter((s) => symbols.includes(s));
}

export function postBasis(event: EventItem, symbol: string) {
  if (event.source !== "X") return "";
  return (
    directBasis(event, symbol) ||
    (event.ai?.links?.[symbol] != null ? "研判关联" : "")
  );
}

export function directBasis(event: EventItem, symbol: string) {
  return (event.x_refs ?? event.ai?.chart_sources)?.[symbol];
}

export function shortBasis(event: EventItem, symbol: string) {
  return postBasis(event, symbol).split(" · ")[0].slice(0, 14);
}

export function XContracts({
  event,
  symbol,
  choose,
  jump,
}: {
  event: EventItem;
  symbol: string;
  choose: (s: string) => void;
  jump: (s: string, at: number) => void;
}) {
  const links = eventContracts(event);
  if (event.source !== "X" || !links.length) return null;
  const groups = [
    { direct: true, title: "原帖关联", hint: "点击合约对照市场反应" },
    {
      direct: false,
      title: "研判关联",
      hint: "由模型推断，未定位到原文中的直接依据",
    },
  ];
  return (
    <section className="xr-list" aria-label={ui("推文关联合约")}>
      {groups.map((g) => {
        const rows = links.filter((s) => !!directBasis(event, s) === g.direct);
        if (!rows.length) return null;
        return (
          <section key={g.title} data-type={g.direct ? "direct" : "inferred"}>
            <div className="xr-heading">
              <b>{g.title}</b>
              <small>{ui(g.hint)}</small>
            </div>
            {rows.map((s) => {
              const evidence = g.direct
                ? postBasis(event, s)
                : event.ai?.links[s];
              return (
                <div key={s} className="xr-item">
                  <button
                    type="button"
                    onClick={() => choose(s)}
                    aria-pressed={s === symbol}
                    aria-label={base(s) + ui(" 市场反应")}
                  >
                    <b>{base(s)}</b>
                    <span>{evidence}</span>
                  </button>
                  <button
                    type="button"
                    aria-label={base(s) + ui(" 发布时 K 线")}
                    onClick={() => jump(s, event.published)}
                  >
                    {ui("K 线")} <ArrowUpRight size={13} />
                  </button>
                </div>
              );
            })}
          </section>
        );
      })}
    </section>
  );
}
