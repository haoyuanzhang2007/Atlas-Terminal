"use client";

import { ui } from "./language";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronUp, ListFilter } from "lucide-react";
import {
  type ChartMarker,
  type StudyData,
  type Coverage,
  type StudyOptions,
  visibleMarkers,
} from "./chart-options";
import { useFeed } from "./data";
import { beijingDateTime } from "./time";
import "./chart-context.css";

type Interval = { start: number; end: number };
type MarkerPage = {
  symbol: string;
  timeframe: string;
  coverage: Coverage;
  markers: ChartMarker[];
};
// Volume and interest are measured on the candle ending at the publication boundary.
export const publicationTime = (m: ChartMarker) =>
  m.kind === "event" && m.id.startsWith("move:activity:") ? m.ts + 1 : m.ts;
export const markerKey = (m: ChartMarker) =>
  JSON.stringify([m.kind, m.kind === "event" ? m.source : "", m.id]);
const briefTime = (t: number, seconds = false) =>
  beijingDateTime(t, seconds).slice(5);
const isX = (m: ChartMarker) => m.kind === "event" && m.source === "X";

function limited(
  coverage: Coverage | undefined,
  events: boolean,
  signals: boolean,
) {
  return (
    !!coverage &&
    ((events && (coverage.events || coverage.posts)) ||
      (signals && coverage.signals))
  );
}

// The live read always follows the last 128 candles. Older windows use one
// short read after drag/zoom settles, never one request per pointer event.
export function useChartWindow(
  live: boolean,
  symbol: string,
  frame: string,
  span: number,
  study: StudyOptions,
  base?: StudyData | null,
) {
  const [visible, setVisible] = useState<Interval | null>(null);
  const [settled, setSettled] = useState("");
  const viewport = useCallback((start: number, end: number) => {
    if (start > 0 && end >= start)
      setVisible((old) =>
        old?.start === start && old.end === end ? old : { start, end },
      );
  }, []);
  const coverage = base?.coverage;
  const events = study.markers,
    signals = !!study.signals;
  const active = live && (events || signals);
  const many = limited(coverage, events, signals);
  let path = "";
  let clipped = false;
  if (
    active &&
    visible &&
    coverage &&
    (visible.start < coverage.start || many)
  ) {
    const width = Math.round((visible.end - visible.start) / span) + 1;
    const block = many || width > 1920 ? span : 32 * span;
    const end = Math.ceil((visible.end + span) / block) * block - 1;
    const start = Math.max(
      1,
      Math.floor(visible.start / block) * block,
      end + 1 - 2048 * span,
    );
    clipped = start > visible.start;
    path =
      "market/markers?" +
      new URLSearchParams({
        symbol,
        frame,
        start: String(start),
        end: String(end),
      });
  }
  useEffect(() => {
    if (!path) {
      setSettled("");
      return;
    }
    const timer = window.setTimeout(() => setSettled(path), 160);
    return () => window.clearTimeout(timer);
  }, [path]);
  const query = path && path === settled ? path : null;
  const archive = useFeed<MarkerPage>(query, 60000);
  const page =
    archive.value?.symbol === symbol && archive.value.timeframe === frame
      ? archive.value
      : null;
  const data = useMemo(() => {
    if (!page || !base) return base;
    // Only one copy if a visible historical page overlaps the live review.
    // Preserve the current snapshot on overlap. The narrower window can add
    // other posts that fell outside a busy live page's limit.
    const keyed = new Map<string, ChartMarker>();
    for (const row of [...page.markers, ...base.markers])
      keyed.set(markerKey(row), row);
    return {
      ...base,
      markers: [...keyed.values()].sort((a, b) => a.ts - b.ts),
    };
  }, [base, page]);
  const error = !!query && !!archive.error;
  const loading = !error && !!path && !page;
  const incomplete =
    clipped || limited(page?.coverage || coverage, events, signals);
  const status = error
    ? "历史标记读取失败，正在重试"
    : loading
      ? "正在读取历史标记"
      : incomplete
        ? "仅显示部分记录，可放大时段细看"
        : "";
  return { status, viewport, visible, data };
}

type Filter = "moves" | "all" | "major" | "x" | "headline" | "signal";
const titles: Record<Filter, string> = {
  all: "全部",
  major: "重要",
  x: "X",
  headline: "新闻与公告",
  moves: "市场异动",
  signal: "技术信号",
};
function belongs(m: ChartMarker, filter: Filter) {
  switch (filter) {
    case "major":
      return m.kind === "event" && (m.score || 0) >= 4;
    case "x":
      return isX(m);
    case "moves":
      return m.kind === "event" && m.source === "市场异动";
    case "headline":
      return m.kind === "event" && !isX(m) && m.source !== "市场异动";
    case "signal":
      return m.kind === "signal";
    default:
      return true;
  }
}

function source(m: ChartMarker) {
  if (m.kind === "signal") return "技术信号";
  switch (m.source) {
    case "X":
      return "X" + (m.author ? " · " + m.author : "");
    case "Official":
      return "官方公告";
    case "Calendar":
      return "经济日历";
    default:
      return m.author || "新闻";
  }
}

export function ContextStrip({
  visible,
  markers,
  available,
  study,
  stride,
  status,
  choose,
}: {
  visible: Interval;
  markers: ChartMarker[];
  available: Set<number>;
  study: StudyOptions;
  stride: number;
  status: string;
  choose: (m: ChartMarker) => void;
}) {
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<Filter>("all");
  const ref = useRef<HTMLButtonElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const list = useMemo(
    () =>
      visibleMarkers(markers, study)
        .filter((m) => {
          const slot = Math.floor(m.ts / stride) * stride;
          return (
            slot >= visible.start && slot <= visible.end && available.has(slot)
          );
        })
        .reverse(),
    [markers, study, available, visible, stride],
  );
  const filters: Filter[] = ["all"];
  if (study.markers) filters.push("major", "x", "headline", "moves");
  if (study.signals) filters.push("signal");
  const filter = filters.includes(category) ? category : "all";
  const rows = list.filter((m) => belongs(m, filter));
  const count = (key: Filter) => list.filter((m) => belongs(m, key)).length;
  const stamp = briefTime(visible.start, stride === 1000);
  const to = briefTime(visible.end, stride === 1000);
  const time =
    stamp + " – " + (to.slice(0, 5) === stamp.slice(0, 5) ? to.slice(6) : to);
  function close() {
    setOpen(false);
    ref.current?.focus({ preventScroll: true });
  }
  useEffect(() => {
    if (!open) return;
    function escape(e: KeyboardEvent) {
      if (e.key === "Escape") close();
    }
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [open]);
  useEffect(() => {
    if (box.current) box.current.scrollTop = 0;
  }, [filter, visible.start]);
  return (
    <section className="cx-pane" aria-label={ui("图中动态")}>
      <button
        ref={ref}
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="cx-toggle"
        title={ui("按屏幕中已显示的 K 线筛选，时间为北京时间")}
      >
        <ListFilter size={14} />
        <b>{ui("图中动态")}</b>
        <time>{time}</time>
        {study.markers && (
          <>
            {!!count("major") && <strong>{ui("重要")} {count("major")}</strong>}
            <span>{ui("新闻与公告")} {count("headline")}</span>
            {!!count("moves") && <span>{ui("市场异动")} {count("moves")}</span>}
            <span className="cx-x">X {count("x")}</span>
          </>
        )}
        {study.signals && <span>{ui("技术信号")} {count("signal")}</span>}
        {status && <em>{ui(status)}</em>}
        {open ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
      </button>
      {open && (
        <div className="cx-archive">
          <div className="cx-nav" role="group" aria-label={ui("图中动态类别")}>
            {filters.map((k) => (
              <button
                key={k}
                type="button"
                onClick={() => setCategory(k)}
                aria-pressed={filter === k}
              >
                {ui(titles[k])} {count(k)}
              </button>
            ))}
            <small>{ui("北京时间 · 按发布或日程时间定位")}</small>
          </div>
          <div className="cx-results" ref={box}>
            {rows.length === 0 && (
              <p>{ui(status || "这一段已载入的 K 线没有匹配记录")}</p>
            )}
            {rows.map((m) => (
              <button
                key={markerKey(m)}
                type="button"
                className="cx-result"
                data-kind={isX(m) ? "x" : m.kind}
                onClick={() => {
                  close();
                  choose(m);
                }}
              >
                <time>{ui(briefTime(publicationTime(m), true))}</time>
                <b>{ui(source(m))}</b>
                <span>
                  {m.kind === "event" ? ui(m.label) : ui(m.detail || m.label)}
                </span>
                {m.kind === "event" ? (
                  <small>
                    {m.score != null ? (
                      <strong data-important={m.score >= 4}>{m.score}/5</strong>
                    ) : m.pending ? (
                      "待评"
                    ) : (
                      ""
                    )}
                    {ui(m.impact?.direction ||
                      (m.basis?.includes("提及") ? "提及" : ""))}
                  </small>
                ) : (
                  <small>{ui("查看规则")}</small>
                )}
              </button>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
