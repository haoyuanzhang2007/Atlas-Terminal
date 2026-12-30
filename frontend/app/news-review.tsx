"use client";

import { ui } from "./language";
import { ArrowRight } from "lucide-react";
import type { EventItem } from "./types";
import { publisher } from "./wire-arrival";
import "./news-review.css";

function grades(event: EventItem) {
  if (event.source !== "News" || !event.ai) return null;
  const { score, quality } = event.ai;
  const pair = quality?.scores;
  const [first, second] = Array.isArray(pair) ? pair.slice(0, 2) : [];
  const valid = [first, second].every(
    (v) => Number.isInteger(v) && v >= 1 && v <= 5,
  );
  const capped =
    typeof quality?.capped === "string" ? quality.capped.trim() : "";
  if (!valid && !capped) return null;
  return {
    first,
    second,
    valid,
    capped,
    score,
    lowered: score < 4 && ((valid && first >= 4) || !!capped),
  };
}

export function NewsGradeTag({ event }: { event: EventItem }) {
  const g = grades(event);
  if (!g?.lowered) return null;
  return (
    <small
      className="review-lower"
      title={ui(g.capped || "初评达到 4 级，复核后的最终重要度低于 4 级。")}
    >
      {g.valid && g.first >= 4
        ? ui("初评 ") + g.first + " → " + g.score
        : ui("证据限分")}
    </small>
  );
}

export function NewsNotice({ event }: { event: EventItem }) {
  const duplicate = event.ai?.notice_duplicate;
  if (event.source !== "News") return null;
  if (event.ai?.notice_stale) {
    return (
      <p className="news-repeated">
        {ui("发布已超过一小时，存入新闻档案，跳过即时提醒。")}
      </p>
    );
  }
  if (!duplicate) return null;
  const label = publisher({ source: "News", id: duplicate.id });
  return (
    <p className="news-repeated">
      {ui("同题快讯已由")}{" "}
      <a
        href={"/events/?story=" + encodeURIComponent("News/" + duplicate.id)}
        target="_blank"
        rel="noopener noreferrer"
      >
        {ui(label)} ↗
      </a>{" "}
      {ui("收录。保留两份原文，")}
      {duplicate.popup && duplicate.telegram
        ? ui("不重复弹窗或推送。")
        : duplicate.popup
          ? ui("不重复弹窗。")
          : ui("不重复推送。")}
    </p>
  );
}

export function NewsGrades({ event }: { event: EventItem }) {
  const g = grades(event);
  if (!g || !event.ai) return null;
  const same = g.first === g.second;
  const status = g.lowered
    ? "复核后降级"
    : g.valid && same
      ? "两轮一致"
      : "两轮有分歧";
  return (
    <section
      aria-label={ui("新闻评级过程")}
      className="news-grades"
      data-lowered={g.lowered}
    >
      <header>
        <b>{g.capped ? ui("按证据限分") : ui(status)}</b>
        <span>{ui("最终")} {g.score}/5</span>
      </header>
      {g.valid && (
        <div>
          <span title={ui(event.ai.model)}>
            {ui("初评")} <b>{g.first}</b>
          </span>
          <ArrowRight size={14} aria-hidden />
          <span title={event.ai.impact_model}>
            {ui("独立复核")} <b>{g.second}</b>
          </span>
          {g.capped && (
            <>
              <ArrowRight size={14} aria-hidden />
              <span>
                {ui("限分后")} <b>{g.score}</b>
              </span>
            </>
          )}
        </div>
      )}
      {g.capped && <p>{ui(g.capped)}</p>}
      {g.lowered && <p>{ui("最终重要度低于 4 级快讯门槛。")}</p>}
    </section>
  );
}
