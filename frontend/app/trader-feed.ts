"use client";

import { useEffect, useRef, useState } from "react";
import { address, explain } from "./reader-tools";
import type { TraderNote } from "./types";

export type RecordKind =
  | "change"
  | "holding"
  | "order"
  | "plan"
  | "view"
  | "unclear"
  | "position"
  | "misc"
  | "pending";
export type Note = TraderNote & {
  origin: "block" | "model";
  person: string;
  group: RecordKind;
  facts: { label: string; value: string }[];
  opposed?: boolean;
};
export type LinkEvidence = {
  basis: "record" | "mention" | "prior";
  source: string;
  excerpt?: string;
};
export type Post = {
  id: string;
  author: string;
  title: string;
  long: boolean;
  url: string | null;
  received: number;
  published: number;
  pending: boolean;
  photo_count: number;
  ocr: number;
  score: number | null;
  category: string;
  summary: string;
  quoted: boolean;
  match?: { field: string; text: string };
  notes: Note[];
  groups: RecordKind[];
  links: Record<string, LinkEvidence>;
};
export type PostBody = {
  title: string;
  quote?: { author?: string; text: string };
  transcripts?: string[];
  photo_count?: number;
};
type Page = {
  asof: number;
  hours: number;
  items: Post[];
  count: number;
  next: number | null;
  truncated: boolean;
};
export const sections = [
  ["all", "全部动态"],
  ["change", "仓位变化"],
  ["holding", "持仓快照"],
  ["intent", "计划与挂单"],
  ["view", "观点与复盘"],
  ["position", "仓位相关"],
  ["more", "其他"],
] as const;
export type Kind = (typeof sections)[number][0];
export type Selection = {
  person: string;
  symbol: string;
  author: string;
  kind: Kind;
};
export const blank: Selection = {
  person: "",
  symbol: "",
  author: "",
  kind: "all",
};
export const names: Record<RecordKind, string> = {
  holding: "持仓快照",
  change: "仓位变化",
  plan: "条件与计划",
  order: "挂单与撤单",
  view: "观点与复盘",
  unclear: "状态待核",
  position: "仓位相关",
  misc: "其他",
  pending: "识别中",
};
export function postLabel(p: Post) {
  if (p.groups.includes("change")) return "仓位变化";
  if (p.groups.includes("holding")) return "持仓快照";
  if (p.groups.includes("order")) return "挂单与撤单";
  if (p.groups.includes("plan")) return "条件与计划";
  return p.category === "noise"
    ? "日常"
    : p.category === "promotion"
      ? "推广"
      : names[p.groups[0]] || "其他";
}
function inGroup(kind: Kind, k: RecordKind) {
  if (kind === "all") return true;
  if (kind === "intent") return k === "plan" || k === "order";
  if (kind === "more") return ["misc", "unclear", "pending"].includes(k);
  return k === kind;
}
export function fits(n: Note, f: Selection) {
  return (
    (!f.person || n.person === f.person) &&
    (!f.symbol || n.symbol === f.symbol) &&
    inGroup(f.kind, n.group)
  );
}
export function matches(p: Post, f: Selection) {
  if (f.author && p.author !== f.author) return false;
  if (f.symbol && !p.links[f.symbol]) return false;
  if (!p.groups.some((k) => inGroup(f.kind, k))) return false;
  if (f.person || (f.symbol && p.notes.length && f.kind !== "all"))
    return p.notes.some((n) => fits(n, f));
  return true;
}

export function menu(rows: Post[], key: "person" | "symbol" | "author") {
  const counts = new Map<string, number>();
  for (const row of rows) {
    const values =
      key === "symbol"
        ? Object.keys(row.links)
        : key === "author"
          ? [row.author]
          : row.notes.map((n) => n.person);
    for (const v of new Set(values))
      if (v) counts.set(v, (counts.get(v) || 0) + 1);
  }
  return Array.from(counts).sort(
    ([a, x], [b, y]) => y - x || a.localeCompare(b, "zh-CN"),
  );
}

export function side(n: Note) {
  if (n.side === "未说明") return "";
  return (n.action === "已平仓" ? "原" : "") + n.side;
}

export function useTraderFeed(hours: number, term: string, demo: boolean) {
  const [query, setQuery] = useState(term.trim());
  const [data, setData] = useState<Page | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const refresh = useRef<() => void>(() => {});
  const [updated, setUpdated] = useState(0);
  useEffect(() => {
    const id = window.setTimeout(
      () => setQuery(term.trim()),
      term.trim() ? 260 : 0,
    );
    return () => window.clearTimeout(id);
  }, [term]);

  useEffect(() => {
    const job = new AbortController();
    const params = new URLSearchParams({
      hours: String(hours),
      q: query,
      limit: "1200",
    });
    let etag = "",
      active = false,
      again = false;
    let change: number | undefined;
    async function update() {
      if (job.signal.aborted) return;
      if (active) {
        again = true;
        return;
      }
      active = true;
      try {
        const signal = AbortSignal.any([
          job.signal,
          AbortSignal.timeout(15000),
        ]);
        const fetchPage = (search: URLSearchParams, tag: string) =>
          fetch(address("traders?" + search, demo), {
            cache: "no-store",
            signal,
            headers: tag ? { "If-None-Match": tag } : undefined,
          });
        const res = await fetchPage(params, etag);
        if (res.status !== 304) {
          if (!res.ok) throw new Error("暂时无法读取交易员动态");
          const page: Page = await res.json();
          const seen = new Set(page.items.map((p) => p.id));
          let batches = 1;
          while (page.next != null && batches++ < 8) {
            const next = new URLSearchParams(params);
            next.set("asof", String(page.asof));
            next.set("offset", String(page.next));
            const result = await fetchPage(next, "");
            if (!result.ok) throw new Error("后续动态未加载，请重试");
            const part: Page = await result.json();
            if (part.next !== null && part.next <= page.next)
              throw new Error("动态已更新，请重新读取");
            for (const row of part.items)
              if (!seen.has(row.id)) {
                page.items.push(row);
                seen.add(row.id);
              }
            page.next = part.next;
            page.truncated ||= part.truncated;
          }
          page.truncated ||= page.next !== null;
          if (!job.signal.aborted) setData(page);
          etag = batches === 1 ? res.headers.get("etag") || "" : "";
        }
        if (!job.signal.aborted) {
          setUpdated(Date.now());
          setError("");
        }
      } catch (error) {
        if (!job.signal.aborted) setError(explain(error));
      } finally {
        active = false;
        if (!job.signal.aborted) {
          setLoading(false);
          if (again) {
            again = false;
            void update();
          }
        }
      }
    }
    function wake() {
      if (document.hidden || change != null) return;
      change = window.setTimeout(() => {
        change = undefined;
        void update();
      }, 145);
    }
    refresh.current = () => {
      setLoading(true);
      void update();
    };
    // A new window or search must never reuse an unrelated sheet on failure.
    setData(null);
    setUpdated(0);
    setLoading(true);
    setError("");
    void update();
    const timer = window.setInterval(wake, 45000);
    window.addEventListener("atlas:event-change", wake);
    window.addEventListener("atlas:bulletins", wake);
    document.addEventListener("visibilitychange", wake);
    return () => {
      job.abort();
      window.clearTimeout(change);
      window.clearInterval(timer);
      window.removeEventListener("atlas:event-change", wake);
      window.removeEventListener("atlas:bulletins", wake);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [hours, query, demo]);
  return {
    data,
    loading: loading || term.trim() !== query,
    error,
    updated,
    reload: () => refresh.current(),
  };
}

export function usePostBody(p: Post, demo: boolean) {
  const [body, setBody] = useState<PostBody | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const needed = p.long || p.quoted || !!p.photo_count;
  useEffect(() => {
    if (!needed) return;
    const job = new AbortController();
    const timer = window.setTimeout(async () => {
      const params = new URLSearchParams({ source: "X", event_id: p.id });
      if (demo) params.set("demo", "true");
      try {
        const result = await fetch("/api/v1/events/detail?" + params, {
          cache: "no-store",
          signal: AbortSignal.any([job.signal, AbortSignal.timeout(12500)]),
        });
        if (!result.ok) throw new Error("原文暂不可用");
        const fresh: PostBody = await result.json();
        if (!job.signal.aborted) {
          setBody(fresh);
          setError("");
        }
      } catch (err) {
        if (!job.signal.aborted) setError(explain(err));
      }
    }, 80);
    return () => {
      window.clearTimeout(timer);
      job.abort();
    };
  }, [p.id, p.pending, p.ocr, p.title, p.photo_count, demo, needed, retry]);
  return {
    body,
    error,
    loading: needed && !error && !body,
    retry: () => {
      setError("");
      setRetry((r) => r + 1);
    },
  };
}
