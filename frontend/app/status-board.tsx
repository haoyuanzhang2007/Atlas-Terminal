"use client";
import { ui } from "./language";
import { useState, type PointerEvent } from "react";
import {
  Activity,
  Check,
  ChevronDown,
  CircleAlert,
  Clock3,
  Cpu,
  Database,
  MemoryStick,
  Minus,
} from "lucide-react";
import { useFeed } from "./data";
import { beijingDateTime, labelTime } from "./time";
import { states, type Status, type Check as Service } from "./types";
import { instrumentName, symbols } from "./instruments";

type Cell = Record<string, number> | null;
type Timeline = {
  start: number;
  width: number;
  size: number;
  at: number | null;
  components: Record<string, Cell[]>;
};
const periods = { "24h": "24 小时", "7d": "7 天", "90d": "90 天" };
const names: Record<string, string> = {
  web: "浏览器前端",
  api: "行情与研究 API",
  "market-worker": "行情采集进程",
  postgres: "PostgreSQL 数据库",
  redis: "Redis 缓存",
  nats: "JetStream 消息队列",
  disk: "数据卷空间",
  tickers: "实时行情",
  "mark-price": "标记价格",
  "funding-rate": "资金费率",
  "open-interest": "持仓量",
  instruments: "合约资料",
  candle1m: "分钟 K 线",
  history: "分钟历史连续性",
  depth: "订单簿",
  Official: "官方公告",
  Calendar: "宏观日历",
  News: "资讯",
  Telegram: "Telegram 通知",
};
const groupNames = {
  platform: "平台服务",
  markets: "行情",
  macro: "宏观与外部来源",
  other: "其他接入",
};
const catalogSymbols = new Set(symbols);

function groupChecks(checks: Service[]) {
  const groups: Record<keyof typeof groupNames, Service[]> = {
    platform: [],
    markets: [],
    macro: [],
    other: [],
  };
  const instruments = new Map<string, Service[]>();
  for (const check of checks) {
    const [prefix, channel] = check.component.split("/", 2);
    if (channel && (catalogSymbols.has(prefix) || prefix.endsWith("USDT"))) {
      groups.markets.push(check);
      const rows = instruments.get(prefix);
      if (rows) rows.push(check);
      else instruments.set(prefix, [check]);
    } else if (channel || ["Official", "Calendar"].includes(prefix)) {
      groups.macro.push(check);
    } else if (["News", "X", "Telegram"].includes(prefix)) {
      groups.other.push(check);
    } else {
      groups.platform.push(check);
    }
  }
  return { groups, instruments };
}

function needsAttention(row: Service) {
  return row.state !== "healthy" && row.state !== "not_configured";
}

function GroupHeading({
  name,
  rows,
  instruments,
  open,
  toggle,
}: {
  name: string;
  rows: Service[];
  instruments?: number;
  open: boolean;
  toggle: () => void;
}) {
  const issues = rows.filter(needsAttention).length;
  return (
    <button className="sb-group-head" aria-expanded={open} onClick={toggle}>
      <ChevronDown size={16} />
      <b>{ui(name)}</b>
      <small>
        {instruments != null && ("" + (instruments) + ui(" 个品种 · "))}
        {rows.length} {ui("个组件")}
      </small>
      {issues > 0 && <em>{issues} {ui("项需关注")}</em>}
    </button>
  );
}
function title(id: string) {
  const key = id.includes("/") ? id.slice(id.indexOf("/") + 1) : id;
  return names[key] || key;
}
function tone(s: string) {
  return s === "healthy"
    ? "ok"
    : s === "down"
      ? "bad"
      : ["maintenance", "degraded", "stale"].includes(s)
        ? "warn"
        : "muted";
}
function totals(c: Cell) {
  const good = c?.healthy || 0,
    bad = c?.down || 0,
    warn = (c?.maintenance || 0) + (c?.degraded || 0) + (c?.stale || 0);
  return {
    good,
    bad,
    warn,
    known: good + bad + warn,
    other: (c?.unknown || 0) + (c?.not_configured || 0),
  };
}
function percent(good: number, known: number) {
  return known ? ((100 * good) / known).toFixed(2) + "%" : "—";
}
function Mark({ state }: { state: string }) {
  const Icon =
    state === "healthy" ? Check : tone(state) === "muted" ? Minus : CircleAlert;
  return (
    <span className={"sb-mark " + tone(state)} aria-hidden="true">
      <Icon size={13} strokeWidth={3} />
    </span>
  );
}
function ResourceStrip({
  status,
  fresh,
}: {
  status: Status | null;
  fresh: boolean;
}) {
  const r = fresh ? status?.resources : null;
  const gib = (bytes: number) =>
    (bytes / 2 ** 30).toLocaleString("zh-CN", { maximumFractionDigits: 1 });
  const capacity = (used?: number, total?: number) =>
    total && used != null
      ? {
          value: (100 * used) / total,
          detail: gib(used) + " / " + gib(total) + " GiB",
        }
      : { value: null, detail: "等待读数" };
  const metrics = [
    {
      label: "CPU",
      icon: Cpu,
      value: r?.cpu_percent ?? null,
      detail: r?.cpu_percent != null ? "全部逻辑核心" : "等待读数",
    },
    {
      label: "内存",
      icon: MemoryStick,
      ...capacity(r?.ram_used_bytes, r?.ram_total_bytes),
    },
    {
      label: "存储",
      icon: Database,
      ...capacity(r?.disk_used_bytes, r?.disk_total_bytes),
    },
  ];
  return (
    <section className="sb-resources" aria-label={ui("服务器资源")}>
      {metrics.map(({ label, icon: Icon, value, detail }) => (
        <div key={label}>
          <div className="sb-resource-head">
            <span>
              <Icon size={16} />
              {ui(label)}
            </span>
            <strong>{value == null ? "—" : value.toFixed(1) + "%"}</strong>
          </div>
          <div className="sb-meter">
            <i style={{ width: (value ?? 0) + "%" }} />
          </div>
          <small>{ui(detail)}</small>
        </div>
      ))}
    </section>
  );
}
function ServiceRow({
  service,
  data,
  size,
  clock,
  fresh,
}: {
  service: Service;
  data: Timeline | null;
  size: number;
  clock: number;
  fresh: boolean;
}) {
  const cells = data?.components[service.component] || [];
  const [active, setActive] = useState<number | null>(null);
  const selected = active != null ? Math.min(size - 1, active) : null;
  const [details, setDetails] = useState(false);
  const current = fresh ? service.state : "unknown";
  let good = 0,
    known = 0;
  for (const cell of cells) {
    const t = totals(cell);
    good += t.good;
    known += t.known;
  }
  function describe(i: number) {
    if (!data) return ui("等待历史观测");
    const start = data.start + i * data.width;
    const end = Math.min(start + data.width - 1, data.at ?? clock);
    const t = totals(cells[i]);
    return (
      beijingDateTime(start).slice(5) +
      " – " +
      (end < start ? ui("当前") : beijingDateTime(end).slice(5)) +
      ui(" 北京时间 · ") +
      (t.known
        ? percent(t.good, t.known) +
          ui(" 可用 · ") +
          t.good +
          "/" +
          t.known +
          ui(" 次正常")
        : ui("无有效观测")) +
      (t.other ? " · " + t.other + ui(" 次状态未知或未接入") : "")
    );
  }
  function locate(e: PointerEvent<HTMLDivElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    setActive(
      Math.max(
        0,
        Math.min(
          size - 1,
          Math.floor(((e.clientX - rect.left) / rect.width) * size),
        ),
      ),
    );
  }
  return (
    <div className="sb-service">
      <div className="sb-service-head">
        <button
          className="sb-service-name"
          aria-expanded={details}
          onClick={() => setDetails(!details)}
        >
          <Mark state={current} />
          <b>{ui(title(service.component))}</b>
          <small>{ui(states[current] || current)}</small>
        </button>
        <strong>
          {percent(good, known)} <small>{ui("可用率")}</small>
        </strong>
      </div>
      {details && (
        <p className="sb-detail">
          {ui(service.component)} · {ui(service.detail)} {ui("· 最近成功")}{" "}
          {service.last_success
            ? beijingDateTime(service.last_success, true) + ui(" 北京时间")
            : "—"}
        </p>
      )}
      <div
        className="sb-bars"
        role="slider"
        aria-label={ui(service.component) + ui(" 历史时段")}
        aria-valuemin={1}
        aria-valuemax={size}
        aria-valuenow={(selected ?? size - 1) + 1}
        aria-valuetext={describe(selected ?? size - 1)}
        tabIndex={0}
        onPointerMove={locate}
        onPointerDown={locate}
        onPointerLeave={() => setActive(null)}
        onFocus={() => setActive(size - 1)}
        onBlur={() => setActive(null)}
        onKeyDown={(e) => {
          const next = (
            {
              ArrowLeft: (selected ?? size - 1) - 1,
              ArrowRight: (selected ?? size - 1) + 1,
              Home: 0,
              End: size - 1,
            } as Record<string, number>
          )[e.key];
          if (next != null) {
            e.preventDefault();
            setActive(Math.max(0, Math.min(size - 1, next)));
          }
        }}
      >
        {Array.from({ length: size }, (_, i) => {
          const t = totals(cells[i]);
          return (
            <i
              key={i}
              className={
                (t.known ? "seen" : "") + (selected === i ? " selected" : "")
              }
            >
              {t.known > 0 && t.warn + t.bad > 0 && (
                <em
                  className={t.bad ? "bad" : "warn"}
                  style={{
                    height:
                      Math.max(16, (100 * (t.bad + t.warn)) / t.known) + "%",
                  }}
                />
              )}
            </i>
          );
        })}
      </div>
      {selected != null && (
        <div className="sb-readout">{describe(selected)}</div>
      )}
    </div>
  );
}
export default function StatusBoard({
  status,
  clock,
}: {
  status: Status | null;
  clock: number;
}) {
  const [period, setPeriod] = useState<keyof typeof periods>("24h"),
    [filter, setFilter] = useState("all"),
    [expanded, setExpanded] = useState<Record<string, boolean>>({}),
    [marketQuery, setMarketQuery] = useState("");
  const { value: data, error } = useFeed<Timeline>(
    "status/availability?period=" + period,
    60000,
  );
  const checks = status?.checks || [],
    fresh = !!status?.at && clock - status.at <= 30000;
  const state = fresh ? status!.state : "unknown";
  const attention = checks.filter(needsAttention),
    optional = checks.filter((r) => r.state === "not_configured");
  const visible =
    filter === "attention"
      ? attention
      : filter === "optional"
        ? optional
        : checks;
  const { groups, instruments } = groupChecks(visible);
  const query = marketQuery.trim().toLowerCase();
  const matchingMarkets = Array.from(instruments).filter(
    ([symbol]) =>
      !query ||
      (symbol + " " + instrumentName(symbol)).toLowerCase().includes(query),
  );
  const defaultOpen = (id: string) => filter !== "all" || id === "platform";
  const isOpen = (id: string) => expanded[id] ?? defaultOpen(id);
  function toggle(id: string) {
    setExpanded((previous) => ({
      ...previous,
      [id]: !(previous[id] ?? defaultOpen(id)),
    }));
  }
  function serviceRows(rows: Service[]) {
    return rows.map((r) => (
      <ServiceRow
        key={r.component}
        service={r}
        data={data}
        size={size}
        clock={clock}
        fresh={fresh}
      />
    ));
  }
  const size = data?.size || { "24h": 96, "7d": 84, "90d": 90 }[period];
  const date = (n: number) =>
    beijingDateTime(n).slice(5, period === "24h" ? 16 : 10);
  return (
    <>
      <div className="sb-page-head">
        <h1>{ui("系统状态")}</h1>
      </div>
      <article className="sb-card">
        <div className="sb-hero">
          <div className={"sb-seal " + tone(state)}>
            {state === "healthy" ? (
              <Check />
            ) : state === "unknown" ? (
              <Clock3 />
            ) : (
              <Activity />
            )}
          </div>
          <h2>
            {state === "healthy"
              ? ui("所有已接入服务运行正常")
              : state === "unknown"
                ? ui("等待最新系统检查")
                : state === "down"
                  ? ui("部分平台服务中断")
                  : ui("部分组件需要关注")}
          </h2>
          <p>
            {ui("服务器")} <span>·</span> {ui("最近检查")}{" "}
            {status?.at ? labelTime(status.at) : "—"} {ui("北京时间")}
          </p>
        </div>
        <ResourceStrip status={status} fresh={fresh} />
        <div className="sb-toolbar">
          <h3>{ui("服务可用性")}</h3>
          <div className="sb-periods">
            {Object.entries(periods).map(([key, label]) => (
              <button
                key={key}
                aria-pressed={period === key}
                onClick={() => setPeriod(key as keyof typeof periods)}
              >
                {ui(label)}
              </button>
            ))}
          </div>
        </div>
        <div className="sb-controls">
          <div className="check-filters">
            {[
              ["all", "全部", checks.length],
              ["attention", "需关注", attention.length],
              ["optional", "未接入", optional.length],
            ].map(([key, label, n]) => (
              <button
                key={key}
                aria-pressed={filter === key}
                onClick={() => {
                  setFilter(String(key));
                  setExpanded({});
                  setMarketQuery("");
                }}
              >
                {ui(String(label))} <span>{n}</span>
              </button>
            ))}
          </div>
          <div className="sb-legend">
            <span>{ui("正常")}</span>
            <span>{ui("异常")}</span>
            <span>{ui("中断")}</span>
            <span>{ui("无观测")}</span>
          </div>
        </div>
        <div className="sb-scale">
          <span>{data ? ui(date(data.start)) : "—"}</span>
          <span>
            {period === "24h"
              ? ui("每格 15 分钟")
              : period === "7d"
                ? ui("每格 2 小时")
                : ui("每格 1 天")}{" "}
            {ui("· 北京时间")}
          </span>
          <span>{ui("现在")}</span>
        </div>
        {(error || (data && (!data.at || clock - data.at > 180000))) && (
          <p role="status" className="sb-note">
            {ui(error || "历史观测等待更新")}
          </p>
        )}
        {(Object.keys(groupNames) as (keyof typeof groupNames)[]).map((id) => {
          const rows = groups[id];
          if (!rows.length) return null;
          return (
            <section className="sb-group" key={id}>
              <GroupHeading
                name={groupNames[id]}
                rows={rows}
                instruments={id === "markets" ? instruments.size : undefined}
                open={isOpen(id)}
                toggle={() => toggle(id)}
              />
              {isOpen(id) &&
                (id === "markets" ? (
                  <div className="sb-market-list">
                    <input
                      type="search"
                      aria-label={ui("搜索行情品种")}
                      placeholder={ui("搜索品种名称或代码")}
                      value={marketQuery}
                      onChange={(e) => setMarketQuery(e.target.value)}
                    />
                    {matchingMarkets.map(([symbol, components]) => (
                      <section className="sb-group" key={symbol}>
                        <GroupHeading
                          name={symbol.replace(/USDT$/, "")}
                          rows={components}
                          open={isOpen(symbol)}
                          toggle={() => toggle(symbol)}
                        />
                        {isOpen(symbol) && serviceRows(components)}
                      </section>
                    ))}
                    {!matchingMarkets.length && (
                      <p className="sb-note">{ui("没有匹配的行情品种")}</p>
                    )}
                  </div>
                ) : (
                  serviceRows(rows)
                ))}
            </section>
          );
        })}
        {!visible.length && (
          <p className="sb-note">
            {!status ? ui("正在读取组件状态") : ui("当前没有匹配的组件")}
          </p>
        )}
        <div className="sb-footnote">
          {ui("可用率按有效探针样本计算，灰色时段不计入。")}
          <span>{ui("JetStream 待处理")} {fresh ? (status?.backlog ?? "—") : "—"}</span>
        </div>
      </article>
    </>
  );
}
