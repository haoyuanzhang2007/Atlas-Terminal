"use client";
import { useEffect, useState } from "react";
import { nextWire } from "./wire-update";
export type Macro = {
  id: string;
  name: string;
  unit: string;
  group: string;
  frequency: string;
  provider: string;
  url: string;
  points: { date: string; value: number; retrieved: number }[];
  status: { success: number | null; error: string | null } | null;
};
export type Depth = {
  symbol: string;
  received: number;
  book: { asks: number[][]; bids: number[][]; ts: number };
  trades: { id: string; ts: number; px: number; sz: number; side: string }[];
  idx: { price: number; ts: number };
};
export type Tape = { symbol: string; received: number; items: Depth["trades"] };

export function mergePrints(current: Depth["trades"], fresh: Depth["trades"]) {
  // Never cast an exchange trade ID to Number. Same-millisecond IDs can be
  // larger than the browser's safe integer range.
  const byId = new Map([...current, ...fresh].map(t => [t.id,t]));
  return [...byId.values()].sort((a,b) =>
    b.ts-a.ts || b.id.length-a.id.length || b.id.localeCompare(a.id)
  ).slice(0,32);
}
export function useFeed<T>(
  path: string | null,
  interval = 30000,
  fixedRate = false,
  forgetWhenInactive = false,
  opening?: { path?: string; seed?: T | null },
) {
  const openingPath = opening?.path;
  const seed = opening?.seed;
  const [snap, setSnap] = useState<{ path: string; value: T } | null>(null),
    [error, setError] = useState("");
  useEffect(() => {
    if (!path) {
      if (forgetWhenInactive) setSnap(null);
      return;
    }
    const route = path,
      ctl = new AbortController();
    let tag = "";
    let latest: T | undefined, generation = 0;
    const acceptsUpdates = route==="events" && !forgetWhenInactive;
    let timer: ReturnType<typeof setTimeout>;
    let busy = false, failures = 0, dirty = false;
    // A private index may include its first document on initial load.
    // Continue checking only the small index on later polls.
    let first = openingPath;
    const wire = route === "events" || route.startsWith("events?symbol=") ||
      (route.startsWith("market/studies?") && route.includes("markers_only=true")) ||
      route.startsWith("market/markers?") ||
      route.startsWith("events/detail?") || route.startsWith("intelligence/timing?") ||
      route.startsWith("intelligence/news-watch?");
    function updateNews(event:Event) {
      if (!acceptsUpdates || document.hidden || !latest || !tag) return;
      const next = nextWire(latest,tag,(event as CustomEvent).detail);
      if (!next) return;
      generation++;
      latest = next.value as T;
      tag = next.version;
      failures=0;
      setError("");
      setSnap({path:route,value:latest});
    }
    function refreshNews(event:Event) {
      if (acceptsUpdates && tag && (event as CustomEvent).detail===tag) return;
      if (busy) dirty = true;
      else void read();
    }
    async function read() {
      clearTimeout(timer);
      if (forgetWhenInactive && document.hidden) setSnap(null);
      if (busy || document.hidden || ctl.signal.aborted) return;
      busy = true;
      const initialGeneration = generation;
      const deadline = new AbortController();
      const expiry = setTimeout(() => deadline.abort(), Math.min(30000, Math.max(5000, interval * 2)));
      const started = performance.now();
      try {
        const r = await fetch("/api/v1/" + (first || route), {
          signal: AbortSignal.any([ctl.signal, deadline.signal]),
          cache: "no-store",
          ...(tag ? {headers:{"If-None-Match":tag}} : {}),
        });
        if (initialGeneration!==generation) return;
        if (tag && r.status===304) {
          failures=0;
          if(!ctl.signal.aborted) setError("");
          return;
        }
        if (!r.ok) throw Error();
        const value: T = await r.json();
        if (generation===initialGeneration && !ctl.signal.aborted && !(forgetWhenInactive && document.hidden)) {
          if(!forgetWhenInactive && (route==="events"||route.startsWith("events?demo=")||route.startsWith("events?symbol="))){
            tag = r.headers.get("ETag") || "";
          }
          if(acceptsUpdates) latest = value;
          first = undefined;
          setSnap({ path: route, value });
          failures = 0;
          setError("");
        }
      } catch {
        if (generation!==initialGeneration) return;
        failures = Math.min(5, failures + 1);
        if (!ctl.signal.aborted) {
          if (forgetWhenInactive) setSnap(null);
          setError("读取失败，正在重试");
        }
      } finally {
        busy = false;
        clearTimeout(expiry);
        if (!ctl.signal.aborted) {
          const delay = fixedRate
            ? interval - ((performance.now() - started) % interval)
            : interval;
          timer = setTimeout(read, dirty ? 50 : failures ? Math.min(60000, interval * 2 ** failures) : delay);
          dirty = false;
        }
      }
    }
    setError("");
    document.addEventListener("visibilitychange", read);
    if (wire) window.addEventListener("atlas:event-change", refreshNews);
    if (acceptsUpdates) window.addEventListener("atlas:wire-update", updateNews);
    if (seed != null && !document.hidden) {
      setSnap({path: route, value: seed});
      timer = setTimeout(read, interval);
    } else void read();
    return () => {
      document.removeEventListener("visibilitychange", read);
      if (wire) window.removeEventListener("atlas:event-change", refreshNews);
      if (acceptsUpdates) window.removeEventListener("atlas:wire-update", updateNews);
      ctl.abort();
      clearTimeout(timer);
    };
  }, [path, interval, fixedRate, forgetWhenInactive, openingPath, seed]);
  return { value: snap?.path === path ? snap?.value : null, error };
}
export function compact(n: unknown) {
  if (n == null || !Number.isFinite(Number(n))) return "—";
  const v = Number(n);
  return new Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumFractionDigits: Math.abs(v) < 1 ? 8 : 2,
  }).format(v);
}
