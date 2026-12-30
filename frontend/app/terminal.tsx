"use client";
import { ui, useLanguage } from "./language";
import LanguageSwitch from "./language-switch";
import type { ChartPlan, TicketDraft } from "./ai-overlay";
import { MarketAssistant } from "./market-assistant";
import { beijingDateTime, labelTime } from "./time";
import { memo, useCallback, useMemo, useState, useEffect, useRef, type ReactNode } from "react";
import { Bell, Moon, Search, Sun, X, PanelsTopLeft } from "lucide-react";
import MonitoringCenter from "./monitoring-center";
import StatusBoard from "./status-board";
import Markets from "./markets";
import { LinkMonitor, MarketPulse } from "./pulse";
import { BrowserMetrics, startBrowserMetrics } from "./browser-metrics";
import { followDesktop } from "./desktop-stream";
import { sourceAlert } from "./source-alert";
import { StreamTiming, type StreamReport } from "./stream-timing";
import MonitorStrip from "./monitor-strip";
import Contract, {type LowerTab} from "./contract";
import {
  defaultStudy,
  useChartOptions,
  type StudyOptions,
} from "./chart-options";
import RelationshipRegistry from "./relationship-registry";
import { CrossDesk } from "./research";
import Portfolio from "./portfolio";
import { useFeed, type Macro, mergePrints } from "./data";
import InformationCenter from "./information-center";
import { MoveMarket } from "./market-moves";
import DeskSearch from "./desk-search";
import { BulletinDesk, announce } from "./bulletin-desk";
import { refreshReaders } from "./wire-update";
import {eventKey} from "./event-timeline";
import { primarySymbol, desktopSymbol, instrumentName, symbols } from "./instruments";
import {
  frameMinutes,
  type Market,
  type Status,
  type Series,
  type HistoryRow,
  type EventItem,
  type AlertItem,
  base,
  states,
} from "./types";

const nav = [
  { id: "overview", label: "市场总览", en: "Overview" },
  { id: "chart", label: "合约终端", en: "Chart Lab" },
  { id: "events", label: "事件中心", en: "Event Desk" },
  { id: "cross", label: "跨资产", en: "Cross-Asset" },
  { id: "risk", label: "仓位与纪律", en: "Risk Desk" },
  { id: "status", label: "系统状态", en: "Status" },
];
function Badge({ state }: { state: string }) {
  return <span className={"badge " + state}>{ui(states[state] || state)}</span>;
}
async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch("/api/v1/" + path, { cache: "no-store", ...options });
  if (!res.ok) throw Error(String(res.status));
  return res.json();
}
function getStored<T>(key: string, initial: T): T {
  try {
    return (
      JSON.parse(localStorage.getItem("atlas." + key) || "null") ?? initial
    );
  } catch {
    return initial;
  }
}
function PanelTitle({ title, action }: { title: string; action?: ReactNode }) {
  return (
    <div className="panel-title">
      <h2>{title}</h2>
      {action}
    </div>
  );
}
function panelPath(id: string) {
  return id === "overview" ? "/" : "/" + id + "/";
}

function pref<T>(k: string, v: T, set: (v: T) => void) {
  localStorage.setItem("atlas." + k, JSON.stringify(v));
  set(v);
}

// Quoting changes at subsecond intervals. Reading a story should not rerender
// the entire information desk on each price tick.
const Reader = memo(InformationCenter);
const EMPTY_EVENTS: EventItem[] = [];

type Incident = {
  component: string;
  started_at: number;
  ended_at: number | null;
  state: string;
  detail: string;
  next_state: string | null;
};
type SavedLayout = {
  name: string;
  page: string;
  symbol: string;
  frame: string;
  width: number;
  side: boolean;
  light: boolean;
  split: "columns" | "rows";
  study: StudyOptions;
  is_default?: boolean;
};
const factory: SavedLayout = {
  name: "",
  page: "overview",
  symbol: primarySymbol,
  frame: "1m",
  width: 300,
  side: true,
  light: true,
  split: "columns",
  study: defaultStudy,
};
function legacyLayout(value: unknown): value is SavedLayout {
  if (!value || typeof value !== "object") return false;
  const l = value as SavedLayout;
  return (
    typeof l.name === "string" &&
    !!l.name.trim() &&
    l.name.length <= 40 &&
    (l.page === "replay" || nav.some((n) => n.id === l.page)) &&
    symbols.includes(l.symbol) &&
    ["1s", "1m", "5m", "15m", "1h", "4h", "1d"].includes(l.frame) &&
    Number.isInteger(l.width) &&
    l.width >= 200 &&
    l.width <= 600 &&
    typeof l.side === "boolean" &&
    typeof l.light === "boolean"
  );
}
function restoredLayouts(value: unknown): SavedLayout[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap(item => {
    const symbol = desktopSymbol(item?.symbol);
    if (!symbol) return [];
    const layout = { ...item, symbol };
    return legacyLayout(layout) ? [currentLayout(layout)] : [];
  });
}
function currentLayout(layout: SavedLayout): SavedLayout {
  return layout.page === "replay" ? { ...layout, page: "risk" } : layout;
}
export default function Terminal({direct = false}: {direct?:boolean}) {
  useLanguage();
  // Static subpages resolve the URL on mount. Do not start an overview
  // (including its account reader) for a workspace that never uses it.
  const [page, setPage] = useState(direct ? "" : "overview"),
    [symbol, setSymbol] = useState(primarySymbol),
    [frame, setFrame] = useState("1m"),
    [light, setLight] = useState(true),
    [side, setSide] = useState(true),
    [width, setWidth] = useState(300);
  const [launcherHost, setLauncherHost] = useState<HTMLSpanElement | null>(null);
  const [ticket,setTicket]=useState<TicketDraft|null>(null);
  const [lower,setLower] = useState<LowerTab>("我的持仓");
  const [monitorOpen,setMonitorOpen] = useState(false);
  const [crossTab,setCrossTab]=useState("联动监控");
  const [aiPlan, setAiPlan] = useState<ChartPlan | null>(null);
  const [linkedLayers, setLinkedLayers] = useState("");
  const [refreshPlan,setRefreshPlan]=useState(0);
  const [overlayError, setOverlayError] = useState("");
  const [fastBook, setFastBook] = useState<Pick<import("./data").Depth,"symbol"|"received"|"book"> | null>(null);
  const [tape, setTape] = useState<import("./data").Tape | null>(null);
  const [market, setMarket] = useState<Market | null>(null),
    [status, setStatus] = useState<Status | null>(null),
    [series, setSeries] = useState<Series | null>(null),
    [wire, setWire] = useState("connecting"),
    [chartError, setChartError] = useState(false);
  const [alerts, setAlerts] = useState<AlertItem[]>([]),
    [history, setHistory] = useState<HistoryRow[]>([]),
    [hours, setHours] = useState(24),
    [component, setComponent] = useState("");
  const { value: incidents, error: incidentError } = useFeed<Incident[]>(
    page === "status"
      ? "status/incidents?hours=" +
          hours +
          (component ? "&component=" + encodeURIComponent(component) : "")
      : null,
    10000,
  );
  const [demo, setDemo] = useState(false),
    [source, setSource] = useState("全部"),
    [search, setSearch] = useState(false);
  const [clock, setClock] = useState(0);
  const timing = useRef<StreamTiming | null>(null);
  const [timings, setTimings] = useState<StreamReport | null>(null);
  const [layouts, setLayouts] = useState<SavedLayout[]>([]),
    [layoutOpen, setLayoutOpen] = useState(false),
    [layoutName, setLayoutName] = useState("");
  const [study, setStudy] = useChartOptions();
  const [split, setSplit] = useState<SavedLayout["split"]>("columns");
  const [layoutBusy, setLayoutBusy] = useState(true),
    [layoutMessage, setLayoutMessage] = useState("");
  const [sectionError, setSectionError] = useState("");
  const [eventTarget,setEventTarget]=useState<EventItem | null>(null);
  const [eventVisit, setEventVisit] = useState(0);
  const [authorFilter,setAuthorFilter]=useState("");
  const eventSelection=eventTarget ? eventKey(eventTarget) : "";
  function openEvent(e: EventItem) {
    setDemo(false);
    setSource(e.source);
    setAuthorFilter("");
    setEventTarget(e);
    setEventVisit(n => n+1);
    go("events");
  }
  const [focus, setFocus] = useState(""),
    [anchor, setAnchor] = useState<number | null>(null);
  const liveChart = page === "chart" && !anchor;
  const clearAiPlan = useCallback(() => {
    setAiPlan(null); setLinkedLayers(""); setOverlayError("");setRefreshPlan(0);
    const url = new URL(location.href);
    if (url.searchParams.has("structure")) {
      url.searchParams.delete("structure");
      window.history.replaceState(null, "", url);
    }
  }, []);
  useEffect(() => {
    if (!liveChart || !linkedLayers) return;
    const ctl = new AbortController();
    setOverlayError("");
    const query = new URLSearchParams({symbol, frame, layers: linkedLayers});
    fetch("/api/v1/assistant/chart?" + query, {signal: ctl.signal})
      .then(async response => {
        if (!response.ok) throw Error();
        const plan: ChartPlan = await response.json();
        if (!ctl.signal.aborted && plan.symbol === symbol && plan.frame === frame) setAiPlan({...plan,recomputed:refreshPlan>0});
      }).catch(() => { if (!ctl.signal.aborted) setOverlayError("图表标注读取失败"); });
    return () => ctl.abort();
  }, [symbol, frame, liveChart, linkedLayers,refreshPlan]);
  const { value: macro, error: macroError } = useFeed<Macro[]>(
    page === "overview" || search ? "macro" : null, 60000,
  );
  const publicDesk = page==="overview" || (page==="events" && !demo);
  const socketRef = useRef<WebSocket | null>(null),
    selection = useRef({ symbol, frame, chart: liveChart, news_patch: publicDesk });
  const workspaceNav = useRef<HTMLElement>(null);
  useEffect(() => {
    const nav = workspaceNav.current;
    const active = nav?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!nav || !active || nav.scrollWidth <= nav.clientWidth) return;
    const tab = active.getBoundingClientRect(),
      viewport = nav.getBoundingClientRect();
    if (tab.left < viewport.left) nav.scrollLeft += tab.left - viewport.left;
    else if (tab.right > viewport.right)
      nav.scrollLeft += tab.right - viewport.right;
  }, [page]);
  const searchBtn = useRef<HTMLButtonElement>(null);
  const go = useCallback((id: string, replace = false) => {
    if(id!=="events"){setEventTarget(null);setAuthorFilter("");}
    clearAiPlan();
    if (replace) window.history.replaceState(null, "", panelPath(id));
    else window.history.pushState(null, "", panelPath(id));
    if (anchor) setFrame(getStored("frame", "1m"));
    setAnchor(null);
    setPage(id);
    window.scrollTo(0, 0);
    setSearch(false);
  }, [anchor,clearAiPlan]);
  useEffect(() => {
    startBrowserMetrics();
    const route = () => {
      const q = new URLSearchParams(location.search);
      setAiPlan(null); setOverlayError(""); setRefreshPlan(0); setLinkedLayers(q.get("structure") || "");
      const target = desktopSymbol(q.get("symbol"));
      if (target) {
        setSymbol(target);
        if (target !== q.get("symbol")) {
          const url = new URL(location.href);
          url.searchParams.set("symbol", target);
          window.history.replaceState(window.history.state, "", url);
        }
      }
      const t = Number(q.get("at"));
      const isAnchor = Number.isSafeInteger(t) && t > 0 && t <= 4102444800000;
      setAnchor(isAnchor ? t : null);
      const targetFrame = q.get("frame") || "1m";
      setFrame(
        isAnchor || q.has("frame")
          ? Object.hasOwn(frameMinutes, targetFrame)
            ? targetFrame
            : "1m"
          : getStored("frame", "1m"),
      );
      const path = location.pathname.split("/")[1] || "overview";
      setPage(nav.some((n) => n.id === path) ? path : "overview");
    };
    route();
    addEventListener("popstate", route);
    const q = new URLSearchParams(location.search);
    const saved = getStored<unknown>("symbol", primarySymbol);
    const restored = desktopSymbol(saved) ?? primarySymbol;
    if (saved !== restored) {
      try { localStorage.setItem("atlas.symbol", JSON.stringify(restored)); } catch {}
    }
    setSymbol(desktopSymbol(q.get("symbol")) ?? restored);
    setLight(getStored("theme-v2", true));
    setSide(getStored("side", true));
    setWidth(getStored("width", 300));
    setSplit(getStored("split", "columns"));
    const cached = getStored<SavedLayout[]>("layouts-v2", []);
    const old = getStored<unknown>("layouts", []);
    const legacy = restoredLayouts(old);
    const restoredCache = restoredLayouts(cached);
    const imports = [...legacy];
    if (Array.isArray(cached)) {
      const renamed = new Set(cached.filter(l => l?.symbol !== desktopSymbol(l?.symbol)).map(l => l?.name));
      imports.push(...restoredCache.filter(l => renamed.has(l.name)));
    }
    let mounted = true;
    const url = location.href;
    const adopt = (saved: SavedLayout[]) => {
      const list = saved.map(currentLayout);
      setLayouts(list);
      const home = list.find((l) => l.is_default);
      if (
        home &&
        location.pathname === "/" &&
        !location.search &&
        location.href === url
      )
        applyLayout(home, true);
    };
    async function loadLayouts() {
      try {
        const list = imports.length
          ? await api<SavedLayout[]>("workspace/layouts/import", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(imports),
            })
          : await api<SavedLayout[]>("workspace/layouts");
        if (!mounted) return;
        localStorage.removeItem("atlas.layouts");
        localStorage.setItem("atlas.layouts-v2", JSON.stringify(list));
        adopt(list);
      } catch {
        if (!mounted) return;
        adopt(restoredCache.length ? restoredCache : legacy);
        setLayoutMessage("布局服务暂不可用，显示浏览器缓存。");
      } finally {
        if (mounted) setLayoutBusy(false);
      }
    }
    void loadLayouts();
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        if (document.querySelector("dialog[open]")) return;
        e.preventDefault();
        setSearch((v) => !v);
      }
      if (e.key === "Escape") {
        setSearch(false);
        setLayoutOpen(false);
      }
    };
    addEventListener("keydown", key);
    setClock(Date.now());
    const timer = setInterval(() => {
      const local = performance.now();
      const session = timing.current;
      setClock(session?.now(local) ?? Date.now());
      setTimings(session && selection.current.chart ? session.read(local) : null);
    }, 1000);
    return () => {
      mounted = false;
      removeEventListener("popstate", route);
      removeEventListener("keydown", key);
      clearInterval(timer);
    };
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = light ? "light" : "dark";
  }, [light]);
  useEffect(() => {
    let closed = false;
    const stop = followDesktop({
      connecting: () => setWire("connecting"),
      online: () => setWire("online"),
      open(socket) {
        const session = new StreamTiming();
        socketRef.current = socket;
        timing.current = session;
        socket.send(JSON.stringify({ ...selection.current, version: 3, tape:selection.current.chart, news:true, news_delta:true, probe: session.probe(performance.now()) }));
      },
      frame(p, lastActivity) {
        const session = timing.current;
        if (!session) return;
        const currentTime = session.receive(p, lastActivity, selection.current.chart ? selection.current.symbol : null);
        if (currentTime && selection.current.chart && (p.depth || p.tape)) setClock(currentTime);
        if (p.status) setStatus(p.status);
        if (selection.current.news_patch && p.wire_update)
          window.dispatchEvent(new CustomEvent("atlas:wire-update",{detail:p.wire_update}));
        if (p.bulletins) announce({...p.bulletins,wireTag:p.wire_update?.to});
        else if (Number.isFinite(p.wire_revision)) refreshReaders(p.wire_update?.to);
        if (p.tape?.symbol === selection.current.symbol && selection.current.chart && p.tape.items?.length) {
          setTape(old => {
            const batch: import("./data").Tape = p.tape;
            if (old?.symbol !== batch.symbol) return batch;
            if (old.received > batch.received) return old;
            return {...batch,items:mergePrints(old.items,batch.items)};
          });
        }
        if (selection.current.chart && p.depth?.symbol === selection.current.symbol) {
          setFastBook(old => old?.symbol === p.depth.symbol && old!.book.ts >= p.depth.book.ts ? old : p.depth);
        }
        if (p.market) setMarket(p.market);
        else if (p.quotes?.length) {
          const changes = new Map<string, Market["instruments"][number]>(
            p.quotes.map((i: Market["instruments"][number]) => [i.symbol, i])
          );
          setMarket(previous => previous && ({ ...previous, instruments: previous.instruments.map(item => {
            const update = changes.get(item.symbol);
            return update ? { ...item, ...update, channels: { ...item.channels, ...update.channels } } : item;
          }) }));
        }
        if (
          p.series &&
          p.series.symbol === selection.current.symbol &&
          p.series.timeframe === selection.current.frame
        ) {
          setSeries(p.series);
          setChartError(false);
        } else if (
          p.patch &&
          p.patch.symbol === selection.current.symbol &&
          p.patch.timeframe === selection.current.frame
        ) {
          const patch: Series & { timestamps: number[] } = p.patch;
          setSeries((current) => {
            if (
              current?.symbol !== patch.symbol ||
              current?.timeframe !== patch.timeframe
            )
              return current;
            const byTime = new Map(
              [...current.bars, ...patch.bars].map((r) => [r.ts, r]),
            );
            const bars = patch.timestamps.flatMap((t) =>
              byTime.has(t) ? [byTime.get(t)!] : [],
            );
            return { ...current, bars, indicators: patch.indicators };
          });
          setChartError(false);
        } else if (!p.market && !p.quotes) {
          setChartError(true);
        }
      },
      offline() {
        socketRef.current = null;
        timing.current = null;
        setWire("offline");
        setFastBook(null);
        setTimings(null);
        setTape(null);
      },
      heartbeat(socket, local) {
        const session = timing.current;
        if (session?.due(local))
          socket.send(JSON.stringify({ type: "clock", version: 3, probe: session.probe(local) }));
      },
    });
    api<Market>("market/overview")
      .then((v) => {
        if (!closed) setMarket(current => current ?? v);
      })
      .catch(() => {});
    api<Status>("status")
      .then((v) => {
        if (!closed) setStatus(current => current ?? v);
      })
      .catch(() => {});
    return () => {
      closed = true;
      stop();
      socketRef.current = null;
      timing.current = null;
    };
  }, []);
  useEffect(() => {
    selection.current = { symbol, frame, chart: liveChart, news_patch: publicDesk };
    setFastBook(old=>liveChart && old?.symbol===symbol?old:null);
    setTape(old=>liveChart && old?.symbol===symbol?old:null);
    if (socketRef.current?.readyState === WebSocket.OPEN)
      socketRef.current.send(
        JSON.stringify({ ...selection.current, version: 3, tape:liveChart, news:true, news_delta:true }),
      );
    if (!liveChart || socketRef.current?.readyState === WebSocket.OPEN) return;
    const ctrl = new AbortController();
    api<Series>(
      "market/candles?instrument_id=" +
        encodeURIComponent("binance:" + symbol) +
        "&timeframe=" +
        frame,
      { signal: ctrl.signal },
    )
      .then((data) => {
        if (!ctrl.signal.aborted && socketRef.current?.readyState !== WebSocket.OPEN) {
          setSeries(data);
          setChartError(false);
        }
      })
      .catch(() => {
        if (!ctrl.signal.aborted) {
          setChartError(true);
        }
      });
    return () => ctrl.abort();
  }, [symbol, frame, page, liveChart, publicDesk]);
  useEffect(() => {
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    async function fetchSection() {
      try {
        if (page === "status") {
          const rows = await api<HistoryRow[]>(
            "status/history?hours=" +
              hours +
              (component ? "&component=" + encodeURIComponent(component) : ""),
          );
          if (active) setHistory(rows);
        } else {
          const a = await api<AlertItem[]>("alerts");
          if (active) setAlerts(a);
        }
        if (active) setSectionError("");
      } catch {
        if (active) setSectionError("记录暂不可用");
      } finally {
        if (active) timer = setTimeout(fetchSection, 10000);
      }
    }
    if(page!=="events") fetchSection();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [page, hours, component, demo]);
  const inst = market?.instruments.find((i) => i.symbol === symbol),
    ch = inst?.channels || {},
    tick = ch.tickers;
  const snapshots =
    series?.symbol === symbol && series.timeframe === frame ? series : null;
  const displayWire = wire;
  const alert = wire==="online" && status?.mode==="binance" ? sourceAlert(status.checks) : null;
  const marketState =
    status?.checks
      .filter((r) => r.component.startsWith(symbol + "/"))
      .map((r) => r.state) || [];
  const quality =
    ["down", "degraded", "stale", "unknown", "not_configured", "healthy"].find(
      (s) => marketState.includes(s),
    ) || "unknown";
  const showSymbol = useCallback((s: string) => {
    pref("symbol", s, setSymbol);
    setSearch(false);
  }, []);
  const selectChart = useCallback((s: string) => {
    showSymbol(s);
    go("chart");
    setAnchor(null);
    window.history.replaceState(null, "", "/chart/?symbol=" + s);
  }, [go,showSymbol]);
  function drawer() {
    pref("side", !side, setSide);
  }
  const modeName =
    market?.mode === "fixture" || status?.mode === "fixture"
      ? "合成测试"
      : status?.mode === "binance"
        ? "公开行情"
        : status
          ? "采集关闭"
          : "连接中";
  const { value: foundEvents, error: eventError } = useFeed<{ items: EventItem[] }>(
    page==="events" && demo ? "events?demo=true" : search || page === "overview" || page==="events" ? "events" : null,
    5000,
  );
  const events = foundEvents?.items || EMPTY_EVENTS;
  const deskEvents = useMemo(() =>
    eventTarget && !events.some(e=>eventKey(e)===eventSelection) ? [eventTarget,...events] : events,
    [events,eventTarget,eventSelection],
  );
  const { value: foundAccounts } = useFeed<{ handle: string }[]>(
    search ? "social/accounts" : null,
  );
  const { value: foundAlerts } = useFeed<AlertItem[]>(search ? "alerts" : null);
  const selectedTab = nav.find((n) => n.id === page) || nav[0];
  async function writeLayout(path: string, method: string, body?: unknown) {
    setLayoutBusy(true);
    setLayoutMessage("");
    try {
      const list = await api<SavedLayout[]>("workspace/layouts" + path, {
        method,
        ...(body
          ? {
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(body),
            }
          : {}),
      });
      pref("layouts-v2", list, setLayouts);
      setLayoutMessage("已同步到服务器。");
      return true;
    } catch {
      setLayoutMessage("同步失败，请重试。");
      return false;
    } finally {
      setLayoutBusy(false);
    }
  }
  function applyLayout(l: SavedLayout, replace = false) {
    pref("symbol", l.symbol, setSymbol);
    pref("frame", l.frame, setFrame);
    pref("width", l.width, setWidth);
    pref("side", l.side, setSide);
    pref("theme-v2", l.light, setLight);
    setAnchor(null);
    pref("split", l.split || "columns", setSplit);
    setStudy(l.study || defaultStudy);
    go(l.page, replace);
    setFrame(l.frame);
    setLayoutOpen(false);
  }
  function information(tab:string) {
    setEventTarget(null);
    setEventVisit(n=>n+1);
    setSource("全部");
    setAuthorFilter("");
    go("events");
    window.history.replaceState(null, "", "/events/?view="+tab);
  }
  const searchList = search ? [
    {key:"information-news",name:"重点新闻 · 复核降级、合约影响与待核实消息",tag:"信息中心",run:()=>information("news")},
    {key:"information-traders",name:"交易员动态 · X 订阅 · 仓位变化与图文依据",tag:"信息中心",run:()=>information("traders")},
    {key:"monitoring", name:"提醒中心 · 价格预警、区间与重点监控",tag:"工具",run:()=>setMonitorOpen(true)},
    ...[["brief","信息中心 · 离开回顾 · 隔夜晨报"],["digests","盘前简报 · 早报与 PDF 存档"],["all","全库检索 · 新闻、X 与图片文字"],["following","我的关注 · 关键词与来源"],["saved","收藏夹 · 事件与笔记"],["timing","来源时效 · 新闻、X 与推送延迟"]].map(([tab,name])=>({
      key:"information-"+tab,name,tag:"信息中心",run:()=>information(tab)
    })),
    ...layouts.map((l) => ({
      key: "layout-" + l.name,
      name: l.name,
      tag: "已存布局",
      run: () => applyLayout(l),
    })),
    ...nav.map((n) => ({
      key: n.id,
      name: n.label,
      alias: n.en,
      tag: "工作区",
      run: () => go(n.id),
    })),
    ...symbols.map((s) => ({
      key: s,
      symbol:s,
      name: instrumentName(s) + " · " + s,
      tag: "Binance 永续",
      run: () => selectChart(s),
    })),
    ...(foundAccounts || []).map((a) => ({
      key: "account-" + a.handle,
      name: "@" + a.handle,
      tag: "X 观察名单",
      run: () => {
        setEventTarget(null);
        setAuthorFilter(a.handle);
        setSource("X");
        go("events");
      },
    })),
    ...(foundAlerts || []).map((a) => ({
      key: a.id,
      name: a.symbol + " " + a.detail,
      tag: ui("信号") + " · " + beijingDateTime(a.at),
      run: () => jump(a.symbol, a.at),
    })),
    ...(macro || []).map((m) => ({
      key: m.id,
      name: ui(m.name) + " " + m.id,
      alias: m.name,
      tag: m.group,
      run: () => {
        go("overview");
        setFocus(m.id);
      },
    })),
  ] : [];
  const jump = useCallback((s: string, t: number) => {
    const chosen = symbols.includes(s) ? s : symbol;
    selectChart(chosen);
    setAnchor(t);
    setFrame("1m");
    window.history.replaceState(
      null,
      "",
      "/chart/?symbol=" + chosen + "&at=" + t,
    );
  }, [symbol,selectChart]);
  return (
    <div
      className="shell"
      style={{ "--risk-width": width + "px" } as React.CSSProperties}
    >
      <header>
        <button
          className="brand"
          onClick={() => go("overview")}
          aria-label={ui("Atlas 市场总览")}
        >
          <strong>
            <span className="brand-mark" aria-hidden="true">
              <svg viewBox="0 0 28 28" width="25" height="25" fill="none" stroke="currentColor" strokeWidth="2.6"><path d="M3 22 13 5l11 17M7 22l10-7 5-8"/></svg>
            </span>{" "}
            Atlas <em>Terminal</em>
          </strong>
        </button>

        <nav aria-label={ui("工作区")} ref={workspaceNav}>
          {nav.map((n) => (
            <button
              key={n.id}
              aria-current={page === n.id ? "page" : undefined}
              className={page === n.id ? "current" : ""}
              onClick={() => go(n.id)}
            >
              {ui(n.label)}
            </button>
          ))}
        </nav>
        <span className="chart-ai-control" ref={setLauncherHost} />
        <BulletinDesk market={market} clock={clock} online={wire === "online"} enabled={status?.mode === "binance"} openEvent={openEvent} jump={jump} library={()=>information("all")}
          trader={post=>information("traders&post="+encodeURIComponent(post.id))}/>
        <button className="icon-btn" type="button" title={ui("提醒中心 · 价格区间和重点监控")} aria-label={ui("提醒中心")}
          onClick={()=>{setLayoutOpen(false);setMonitorOpen(true)}}><Bell size={16}/></button>
        <button
          className="search-btn"
          ref={searchBtn}
          onClick={() => {
            setLayoutOpen(false);
            setSearch(true);
          }}
        >
          <Search size={15} />
          <span>{ui("搜索")}</span>
          <kbd>Ctrl K</kbd>
        </button>
        <button
          className="icon-btn"
          title={ui("保存与恢复布局")}
          aria-label={ui("保存与恢复布局")}
          onClick={() => {
            setLayoutOpen(!layoutOpen);
            setSearch(false);
          }}
        >
          <PanelsTopLeft size={16} />
        </button>
        <LanguageSwitch />
        <button
          className="icon-btn"
          title={ui("切换主题")}
          aria-label={ui("切换主题")}
          onClick={() => pref("theme-v2", !light, setLight)}
        >
          {light ? <Moon size={16} /> : <Sun size={16} />}
        </button>
      </header>
      <main
        className={
          "workspace " +
          (page === "chart"
            ? "expanded"
            : page === "status"
              ? "status-workspace"
              : "")
        }
      >
        {!page && <div className="empty" role="status">{ui("正在打开工作区…")}</div>}
        {page && page !== "chart" && page !== "status" && page !== "risk" && page !== "events" && (
          <div className="intro">
            <div>
              <h1>{ui(selectedTab.label)}</h1>
            </div>
            <div className="intro-tools">
              <span className="env">{ui(modeName)}</span>
            </div>
          </div>
        )}
        {page === "overview" && <MarketPulse open={selectChart} instruments={market?.instruments || []}
          clock={clock} connected={displayWire === "online"} go={go} events={foundEvents?.items} openEvent={openEvent}/>}
        {page === "overview" && (
          <Markets
            instruments={market?.instruments || []}
            macro={macro || []}
            macroError={macroError}
            monitor={
              <MonitorStrip
                status={status}
                instruments={market?.instruments || []}
                frame={frame}
                light={light}
                events={foundEvents?.items || []}
                alerts={alerts}
                jump={jump}
                openEvent={openEvent}
                open={selectChart}
                go={go}
              />
            }
            open={selectChart}
            focus={focus}
            setFocus={setFocus}
          />
        )}
        {page === "chart" && (
          <Contract ticket={ticket?.symbol===symbol ? ticket : null} consumed={()=>setTicket(null)} fastBook={fastBook?.symbol===symbol && liveChart ? fastBook : null} tape={tape?.symbol===symbol && liveChart ? tape : null} key={symbol + "/" + !!anchor}
            lower={lower} setLower={setLower}
            timings={timings?.symbol===symbol && displayWire==="online" && liveChart ? timings : null}
            aiPlan={liveChart && aiPlan?.symbol === symbol && aiPlan.frame === frame ? aiPlan : null}
            clearAiPlan={clearAiPlan}
            recompute={()=>{
              const layers=aiPlan?.layers || aiPlan?.annotations.map(a=>a.kind);
              if(layers?.length){setLinkedLayers(layers.join(","));setRefreshPlan(n=>n+1);}
            }}
            symbol={symbol}
            instruments={market?.instruments || []}
            frame={frame}
            series={snapshots}
            light={light}
            quality={
              chartError
                ? "行情读取失败"
                : displayWire !== "online"
                  ? "连接中断"
                  : states[quality]
            }
            clock={clock}
            side={side}
            width={width}
            split={split}
            study={study}
            setStudy={setStudy}
            resize={(v) => pref("width", v, setWidth)}
            alerts={alerts}
            anchor={anchor}
            layout={drawer}
            select={selectChart}
            setFrame={(v) => {
              clearAiPlan();
              if (anchor) {
                setFrame(v);
                const u = new URL(location.href);
                u.searchParams.set("frame", v);
                window.history.replaceState(null, "", u);
              } else {
                pref("frame", v, setFrame);
                const u = new URL(location.href);
                if (u.searchParams.has("frame")) {
                  u.searchParams.set("frame", v);
                  window.history.replaceState(null, "", u);
                }
              }
            }}
            go={go}
            clearAnchor={() => selectChart(symbol)}
          />
        )}
        {page==="cross" && <div className="cross-work">
          <nav className="cross-nav">{["联动监控","基准 / 对照 研究","自定义关系"].map(name=>
            <button key={name} aria-pressed={crossTab===name} onClick={()=>setCrossTab(name)}>{ui(name)}</button>)}</nav>
          {crossTab==="联动监控"?<LinkMonitor open={selectChart}/>:crossTab==="自定义关系"?<RelationshipRegistry/>:<CrossDesk/>}
        </div>}
        {page === "risk" && (
          <Portfolio instruments={market?.instruments || []} open={selectChart} />
        )}
        {page === "events" && (
            <MoveMarket.Provider value={market}>
            <Reader demo={demo} setDemo={setDemo}
              key={eventSelection+"|"+authorFilter+"|"+eventVisit}
              initialSelection={eventSelection}
              initialFilter={authorFilter}
              clock={clock}
              events={deskEvents}
              status={status}
              source={source}
              setSource={setSource}
              symbol={symbol}
              jump={jump}
              sectionError={eventError}
            />
            </MoveMarket.Provider>
        )}
        {page === "status" && (
          <>
            <StatusBoard status={status} clock={clock} />
            <section className="panel activity">
              <BrowserMetrics />
              <PanelTitle
                title={ui("状态历史")}
                action={
                  <div className="filter-select">
                    <select
                      aria-label={ui("历史组件")}
                      value={component}
                      onChange={(e) => setComponent(e.target.value)}
                    >
                      <option value="">{ui("全部组件")}</option>
                      {status?.checks.map((r) => (
                        <option key={r.component} value={r.component}>{ui(r.component)}</option>
                      ))}
                    </select>
                    <select
                      aria-label={ui("历史范围")}
                      value={hours}
                      onChange={(e) => setHours(Number(e.target.value))}
                    >
                      <option value={24}>{ui("24 小时")}</option>
                      <option value={168}>{ui("7 天")}</option>
                      <option value={720}>{ui("30 天")}</option>
                    </select>
                  </div>
                }
              />
              <div className="status-table">
                <table>
                  <tbody>
                    {history.map((r) => (
                      <tr key={r.id}>
                        <td>{beijingDateTime(r.at, true)}</td>
                        <td>{ui(r.component)}</td>
                        <td>
                          <Badge state={r.state} />
                        </td>
                        <td>{ui(r.detail)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {(!history.length || sectionError) && (
                  <div className="empty">
                    {ui(sectionError || "所选窗口暂无状态变化")}
                  </div>
                )}
              </div>
              <PanelTitle title={ui("故障与恢复")} />
              <div className="status-table">
                <table>
                  <thead>
                    <tr>
                      {[
                        "组件",
                        "开始 (北京时间)",
                        "结束 (北京时间)",
                        "持续时间",
                        "结果 / 原因",
                      ].map((k) => (
                        <th key={k}>{ui(k)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {incidents?.map((r) => (
                      <tr key={r.component + r.started_at}>
                        <td>{ui(r.component)}</td>
                        <td>{beijingDateTime(r.started_at)}</td>
                        <td>
                          {r.ended_at ? beijingDateTime(r.ended_at) : "—"}
                        </td>
                        <td>
                          {Math.max(
                            0,
                            Math.round(
                              ((r.ended_at ?? clock) - r.started_at) / 1000,
                            ),
                          )}{" "}
                          {ui("秒")}
                        </td>
                        <td>
                          {r.ended_at
                            ? r.next_state === "healthy"
                              ? ui("已恢复")
                              : ui(states[r.next_state || "unknown"])
                            : ui("尚无结束记录")}{" "}
                          · {ui(r.detail)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {(incidentError || !incidents?.length) && (
                  <div className="empty">
                    {ui(incidentError ||
                      (!incidents ? "查询中" : "所选窗口暂无故障记录"))}
                  </div>
                )}
              </div>
            </section>
          </>
        )}
      </main>
      {monitorOpen && <MonitoringCenter instruments={market?.instruments || []} initial={symbol}
        online={displayWire==="online"} clock={clock} close={()=>setMonitorOpen(false)}
        chart={selectChart} jump={jump}/>}
      {overlayError && <div role="alert">{ui(overlayError)}</div>}
      <MarketAssistant launcherHost={launcherHost} symbol={symbol} frame={liveChart ? frame : undefined}
        onTicket={draft=>{
          if(!symbols.includes(draft.symbol))return;
          selectChart(draft.symbol); setSide(true);setTicket(draft);
        }}
        onChart={plan => {
          if(!symbols.includes(plan.symbol) || !Object.hasOwn(frameMinutes,plan.frame))return;
          if(!liveChart || plan.symbol!==symbol)selectChart(plan.symbol);
          clearAiPlan();
          pref("frame", plan.frame, setFrame);
          const url = new URL(location.href);
          url.searchParams.set("frame", plan.frame);
          window.history.replaceState(null, "", url);
          setAiPlan(plan);
        }} />
      <footer>
        <span className={"wire " + displayWire}>
          <i />
          {displayWire === "online"
            ? ui("终端已连接")
            : displayWire === "connecting"
              ? ui("正在连接")
              : ui("已断连 · 行情可能陈旧")}
        </span>
        <span className="foot-divider" />
        <span>{ui("服务节点")}</span>
        <span className="footer-quote">
          {base(symbol)}　{labelTime(tick?.ts)} {ui("北京时间 · 合约")}{displayWire==="online" ? ui(states[quality]) : ui("待更新")}
        </span>
        {alert && <button className="source-alert" title={ui(alert.detail)}
          onClick={()=>information("timing&feed="+encodeURIComponent(alert.feed))}>
          {ui(alert.label)}
        </button>}
        <button aria-label={ui("查看系统状态")} onClick={() => go("status")}>
          {ui("查看系统状态")}{status && status.state!=="healthy" ? " · "+ui(states[status.state] || "待核验") : ""}
        </button>
        <time>{labelTime(clock)} {ui("北京时间")}</time>
      </footer>
      {layoutOpen && (
        <dialog open className="dialog" aria-label={ui("工作区布局")}>
          <div className="panel-title">
            <h2>{ui("工作区布局")}</h2>
            <button onClick={() => setLayoutOpen(false)} aria-label={ui("关闭布局")}>
              <X size={16} />
            </button>
          </div>
          <label className="layout-direction">
            {ui("合约面板排列")}
            <select
              aria-label={ui("合约面板排列")}
              value={split}
              onChange={(e) =>
                pref("split", e.target.value as SavedLayout["split"], setSplit)
              }
            >
              <option value="columns">{ui("并排")}</option>
              <option value="rows">{ui("上下分区")}</option>
            </select>
          </label>
          <form
            className="desk-form"
            onSubmit={async (e) => {
              e.preventDefault();
              const name = layoutName.trim();
              if (
                name &&
                !layoutBusy &&
                (await writeLayout("", "PUT", {
                  name,
                  page,
                  symbol,
                  frame,
                  width,
                  side,
                  light,
                  study,
                  split,
                }))
              )
                setLayoutName("");
            }}
          >
            <label>
              {ui("布局名称")}
              <input
                required
                maxLength={40}
                value={layoutName}
                onChange={(e) => setLayoutName(e.target.value)}
              />
            </label>
            <button className="primary" disabled={layoutBusy}>
              {ui("保存当前布局")}
            </button>
          </form>
          {layouts.map((l) => (
            <div className="layout-entry" key={l.name}>
              <button onClick={() => applyLayout(l)}>
                {l.name}　
                <small>
                  {ui(nav.find((n) => n.id === l.page)?.label || "")} · {l.frame}
                </small>
              </button>
              <button
                disabled={layoutBusy}
                aria-pressed={!!l.is_default}
                onClick={() =>
                  writeLayout(
                    "/default" +
                      (l.is_default
                        ? ""
                        : "?name=" + encodeURIComponent(l.name)),
                    "PUT",
                  )
                }
              >
                {l.is_default ? ui("默认首页") : ui("设为首页")}
              </button>
              <button
                disabled={layoutBusy}
                onClick={() =>
                  writeLayout("?name=" + encodeURIComponent(l.name), "DELETE")
                }
              >
                {ui("移除")}
              </button>
            </div>
          ))}
          <button
            className="utility"
            disabled={layoutBusy}
            onClick={async () => {
              if (await writeLayout("/default", "PUT")) {
                localStorage.removeItem("atlas.indicator-template");
                applyLayout(factory);
              }
            }}
          >
            {ui("恢复初始布局")}
          </button>
          {layoutMessage && <small role="status">{ui(layoutMessage)}</small>}
        </dialog>
      )}
      {search && <DeskSearch fixed={searchList} clock={clock} events={foundEvents?.items || events} open={openEvent}
        close={()=>{setSearch(false);searchBtn.current?.focus();}}/>}
    </div>
  );
}
