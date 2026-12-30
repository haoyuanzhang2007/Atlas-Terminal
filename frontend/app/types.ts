export type Channel = {
  ts: number;
  received: number;
  [key: string]: number | string | null;
};
export type Instrument = {
  symbol: string;
  instrument_id: string;
  channels: Record<string, Channel>;
  trail: number[];
};
export type Market = { mode: string; instruments: Instrument[] };
export type Check = {
  component: string;
  state: string;
  detail: string;
  last_success: number | null;
};
export type Status = {
  state: string;
  at: number;
  checks: Check[];
  mode: string;
  resources?: {
    cpu_percent: number | null;
    ram_used_bytes: number;
    ram_total_bytes: number;
    disk_used_bytes: number;
    disk_total_bytes: number;
  } | null;
  disk_free_gb: number | null;
  backlog: number | null;
};
export type Bar = {
  ts: number;
  o: number;
  h: number;
  l: number;
  c: number;
  vol: number;
  closed: boolean;
  count: number;
};
export const frameMinutes: Record<string, number> = {
  "1s": 1 / 60,
  "1m": 1,
  "5m": 5,
  "15m": 15,
  "1h": 60,
  "4h": 240,
  "1d": 1440,
};
export type Series = {
  indicator_asof?: number | null;
  symbol: string;
  timeframe: string;
  bars: Bar[];
  indicators: Record<string, number | null>;
};
export type HistoryRow = {
  id: number;
  at: number;
  component: string;
  state: string;
  detail: string;
};
export type TraderNote = {
  actor: string;
  instrument: string;
  symbol: string;
  source: string;
  side: string;
  action: string;
  evidence: string;
};
export type EventImpact = {
  direction: "利好" | "利空" | "中性" | "暂不明确";
  reason: string;
  path?: string;
  change?: string;
  driver?: string;
  caveat?: string;
  peer_evidence?: string;
};
export type EventItem = {
  x_refs?: Record<string,string>;
  match?: {field:string;text:string;term:string}|null;
  ai?: {notice_stale?:boolean;notice_duplicate?:{id:string;popup:boolean;telegram:boolean};chart_sources?:Record<string,string>;observations?:TraderNote[];category?:string;summary_omitted?:boolean;news_kind?:string;summary_basis?:string;quality?:{capped?:string;scores?:number[];removed?:number;uncertain?:number};provider?:string; summary?:string; transcripts?:string[]; quote?:{author?:string;text:string}; impact_model?:string; evidence?:Record<string,string>;score: number; confidence: number; reason: string; links: Record<string,string>; impacts?: Record<string,EventImpact>; model: string; reviewed: boolean} | null;
  ai_pending?: boolean;
  ai_archived?: boolean;
  has_detail?: boolean;
  event_type?: string;
  topic_label?: string;
  topic_evidence?: string;
  entity_labels?: string[];
  related_instruments?: string[];
  importance?: number;
  importance_reasons?: string[];
  group_id?: string;
  report_count?: number;
  reports?: {
    id: string;
    source: string;
    author?: string;
    title: string;
    url?: string;
    published: number;
    received?: number | null;
    match: string;
  }[];
  category?: string;
  received?: number;
  entities?: string[];
  id: string;
  published: number;
  scheduled?: number | null;
  url?: string;
  author?: string;
  source: string;
  title: string;
  symbol: string;
};
export type AlertItem = {
  severity: string;
  rule: string;
  dedupe_key: string;
  expires_at: number;
  cooldown_seconds: number;
  aggregation_window: number;
  grouped_count: number;
  related_event_ids: string[];
  telegram_state?: string;
  telegram_message_id?: number;
  invalidation_price?: number;
  features?: Record<string, unknown>;
  transitions?: { state: string; at: number; reason: string }[];
  delivery_state: string;
  lifecycle: string;
  id: string;
  at: number;
  symbol: string;
  detail: string;
};
export const states: Record<string, string> = {
  healthy: "正常",
  stale: "陈旧",
  degraded: "降级",
  down: "中断",
  unknown: "等待检查",
  maintenance: "维护",
  not_configured: "未接入",
};
export const fmt = (n: unknown, digits = 2) =>
  n != null && Number.isFinite(Number(n))
    ? Number(n).toLocaleString("en-US", {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      })
    : "—";
export const base = (s: string) => s.replace(/USDT$/, "");
export function priceDigits(instrument?: Instrument) {
  const tick = Number(instrument?.channels.instruments?.tickSz);
  if (!Number.isFinite(tick) || tick <= 0) return 2;
  const [coefficient, exponent = "0"] = String(tick).split("e");
  const decimals = (coefficient.split(".")[1]?.length ?? 0) - Number(exponent);
  return Math.min(12, Math.max(2, decimals));
}
export function delta(i?: Instrument) {
  const t = i?.channels.tickers;
  return t?.last != null && t?.open24h && Number(t.open24h) > 0
    ? (Number(t.last) / Number(t.open24h) - 1) * 100
    : null;
}
export function pct(n: number | null) {
  return n === null ? "—" : (n >= 0 ? "+" : "") + fmt(n) + "%";
}
