"use client";

import { ui } from "./language";
import { useEffect, useState } from "react";
import {
  ArrowUpRight,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  Newspaper,
} from "lucide-react";
import { useFeed } from "./data";
import { symbols } from "./instruments";
import { base } from "./types";
import { beijingDateTime } from "./time";
import { address } from "./reader-tools";
import { PaperChart, type Tracks } from "./paper-chart";

type Jump = (symbol: string, when: number) => void;
type Index = {
  id: string;
  cutoff: number;
  state: string;
  bytes: number;
  structured: boolean;
};
type Reading = { items: Index[]; next?: number; opening?: Issue | null };
type Row = {
  symbol: string;
  price: number | null;
  fresh: boolean;
  change: number | null;
  hour: number | null;
  vol_ratio: number | null;
  oi_hour: number | null;
};
type Projection = {
  symbol: string;
  bias: string;
  confirm: string;
  invalidation: string;
  technical: string;
  catalyst: string;
  reason: string;
};
type Block = { kind: string; text?: string; rows?: string[][] };
type Legacy = { number: number; blocks: Block[] };
type Report = {
  start: number;
  lead: string;
  moves: string;
  markets: Row[];
  news: {
    id: number;
    source: string;
    headline: string;
    impact: string;
    time: string;
    channel: string;
    external_id?: string;
    url?: string;
    late?: boolean;
    available?: string;
  }[];
  agenda: { title: string; source: string; time: string; scheduled: number }[];
  outlook: Projection[];
  charts?: Tracks;
};
type Issue = {
  charts?: Tracks;
  id: string;
  cutoff: number;
  state: string;
  caption?: string;
  report?: Report;
  pages?: Legacy[];
};
type Plan = {
  symbol: string;
  label: string;
  bias: string;
  item?: Projection;
  blocks?: Block[];
};

const states: Record<string, string> = {
  accepted: "Telegram 接口已确认",
  ready: "已生成",
  unknown: "送达待核实",
  sending: "发送中",
  rejected: "未送达",
};
const isOpen = (id: string) => id.endsWith("-open");
const title = (id: string) => (isOpen(id) ? "美股开盘前报" : "美股盘前早报");
const edition = (id: string) => (isOpen(id) ? "开盘前报" : "盘前早报");
const et = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const decimal = (n: number | null) => (n == null ? "—" : n.toFixed(2));
const signed = (n: number | null) =>
  n == null ? "—" : (n > 0 ? "+" : "") + decimal(n);

function MarketTable({
  rows,
  cutoff,
  jump,
}: {
  rows: string[][];
  cutoff: number;
  jump: Jump;
}) {
  return (
    <div className="paper-table">
      <table>
        <thead>
          <tr>
            {rows[0].map((label, i) => (
              <th key={i}>{ui(label)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.slice(1).map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => {
                const symbol =
                  j === 0 ? symbols.find((s) => base(s) === cell) : null;
                const sign =
                  j > 1 && j !== 4 ? Math.sign(Number.parseFloat(cell)) : 0;
                return (
                  <td
                    key={j}
                    data-sign={
                      sign > 0 ? "positive" : sign < 0 ? "negative" : undefined
                    }
                  >
                    {symbol ? (
                      <button
                        onClick={() => jump(symbol, cutoff)}
                        title={ui("在截稿时间查看 K 线")}
                      >
                        {ui(cell)}
                        <ArrowUpRight size={12} />
                      </button>
                    ) : (
                      cell
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TextBlocks({
  blocks,
  cutoff,
  jump,
}: {
  blocks: Block[];
  cutoff: number;
  jump: Jump;
}) {
  return (
    <>
      {blocks.map(({ kind, text, rows }, i) => {
        if (kind === "grid" && rows?.length)
          return (
            <MarketTable key={i} rows={rows} cutoff={cutoff} jump={jump} />
          );
        if (!text) return null;
        if (kind === "section" || kind === "title")
          return <h3 key={i}>{text}</h3>;
        if (kind === "heading") return <h4 key={i}>{text}</h4>;
        if (kind === "note")
          return <small key={i}>{text.replace(/查看原文\s*↗?$/, "")}</small>;
        return (
          <p
            key={i}
            data-kind={kind}
            data-rule={
              text.startsWith("确认")
                ? "confirm"
                : text.startsWith("失效")
                  ? "invalid"
                  : undefined
            }
          >
            {text}
          </p>
        );
      })}
    </>
  );
}

function splitLegacy(pages: Legacy[]) {
  const body: Block[] = [],
    plans: Plan[] = [];
  let plan: Plan | undefined;
  for (const page of pages) {
    const first = page.blocks[0];
    const match =
      first?.kind === "title"
        ? first.text?.match(/^(.+?)\s*[/／]\s*(偏涨|偏跌|震荡|证据不足)$/)
        : null;
    if (match) {
      const full = page.blocks[1]?.text || "";
      const symbol = symbols.find((s) => full.startsWith(s)) || "";
      plan = { symbol, label: match[1].trim(), bias: match[2], blocks: [] };
      plans.push(plan);
    }
    const content = match ? page.blocks.slice(2) : page.blocks;
    (plan?.blocks || body).push(...content);
  }
  if (body[0]?.kind === "title") {
    body.shift();
    if (body.at(0)?.kind === "note" && body[0].text?.includes("北京"))
      body.shift();
  }
  return { body, plans };
}

function Native({
  data,
  cutoff,
  jump,
}: {
  data: Report;
  cutoff: number;
  jump: Jump;
}) {
  const rows = data.markets.filter((r) => r.fresh && r.change != null);
  const up = rows.filter((r) => r.change! > 0).length,
    down = rows.filter((r) => r.change! < 0).length;
  return (
    <>
      <p data-kind="lead">{data.lead}</p>
      <div className="paper-breadth">
        <div>
          <b>{ui("上涨")} {up}</b>
          <span>
            {ui("持平")} {rows.length - up - down}　{ui("不可比")}{" "}
            {data.markets.length - rows.length}
          </span>
          <b>{ui("下跌")} {down}</b>
        </div>
        {rows.length > 0 && (
          <div aria-hidden="true">
            <i style={{ flex: up }} />
            <i style={{ flex: rows.length - up - down }} />
            <i style={{ flex: down }} />
          </div>
        )}
        <small>
          {ui("窗口从北京时间")} {beijingDateTime(data.start).slice(5)} {ui("开始")}
        </small>
      </div>
      {data.news.length > 0 && <h3>{ui("关键消息与影响")}</h3>}
      {data.news.map((n) => (
        <section className="paper-story" key={n.id}>
          <h4>{n.headline}</h4>
          <p>{n.impact}</p>
          <small>
            {n.channel === "X" ? "X · " : ""}
            {n.source}　{n.time} ET
            {n.late && n.available && ui("　·　" + n.available) + ui(" ET 收录")}
            {n.external_id && (
              <a
                href={
                  "/events/?story=" +
                  encodeURIComponent(n.channel + "/" + n.external_id)
                }
              >
                {ui("终端原文")} <ArrowUpRight size={12} />
              </a>
            )}
            {n.url && /^https?:\/\//.test(n.url) && (
              <a href={n.url} target="_blank" rel="noreferrer">
                {ui("来源")} <ExternalLink size={11} />
              </a>
            )}
          </small>
        </section>
      ))}
      {data.agenda?.length > 0 && (
        <>
          <h3>{ui("当时已排期的事件")}</h3>
          {data.agenda.map((e, i) => (
            <section className="paper-agenda" key={i}>
              <time>{beijingDateTime(e.scheduled).slice(5)}</time>
              <span>
                {e.title} <small>{e.source} {ui("· 北京时间")}</small>
              </span>
            </section>
          ))}
        </>
      )}
      <h3>{ui("合约异动")}</h3>
      <p>{data.moves}</p>
      <MarketTable
        rows={[
          ["合约", "价格", "窗口 %", "1小时 %", "量比", "持仓 %"],
          ...data.markets.map((r) => [
            base(r.symbol),
            r.price == null
              ? "—"
              : r.price.toLocaleString("en-US", {
                  maximumSignificantDigits: 8,
                }) + (r.fresh ? "" : "*"),
            signed(r.change),
            signed(r.hour),
            decimal(r.vol_ratio),
            signed(r.oi_hour),
          ]),
        ]}
        cutoff={cutoff}
        jump={jump}
      />
      <small>
        {ui("USDT 计价。* 表示报价已过期。量比为近一小时与前一小时成交量之比。持仓为总持仓数量的小时变化。")}
      </small>
    </>
  );
}

function Plans({
  items,
  cutoff,
  jump,
  charts,
  legacy,
}: {
  charts?: Tracks;
  legacy: boolean;
  items: Plan[];
  cutoff: number;
  jump: Jump;
}) {
  const [at, setAt] = useState(0);
  const plan = items[at] || items[0];
  const item = plan?.item;
  return (
    <aside className="paper-plans">
      <header>
        <h2>{ui("开盘观察")}</h2>
        <small>{ui("纽约 09:30–10:00")}</small>
      </header>
      {plan ? (
        <>
          <div className="paper-tabs">
            {items.map((p, i) => (
              <button key={i} aria-pressed={at === i} onClick={() => setAt(i)}>
                {ui(p.label)}
              </button>
            ))}
          </div>
          <section className="paper-plan" key={at}>
            <div className="paper-plan-top">
              <strong>{ui(plan.label)}</strong>
              <span data-bias={plan.bias}>{ui(plan.bias)}</span>
              {plan.symbol && (
                <button onClick={() => jump(plan.symbol, cutoff)}>
                  {ui("当时 K 线")} <ArrowUpRight size={13} />
                </button>
              )}
            </div>
            <PaperChart
              symbol={plan.symbol}
              legacy={legacy}
              track={charts?.[plan.symbol]}
            />
            {item ? (
              <>
                <p>{item.reason}</p>
                <p data-rule="confirm">
                  <b>{ui("确认")}　</b>
                  {item.confirm}
                </p>
                <p data-rule="invalid">
                  <b>{ui("失效")}　</b>
                  {item.invalidation}
                </p>
                <h4>{ui("价格结构")}</h4>
                <p>{item.technical}</p>
                <h4>{ui("消息与分歧")}</h4>
                <p>{item.catalyst}</p>
              </>
            ) : (
              <TextBlocks
                blocks={plan.blocks || []}
                cutoff={cutoff}
                jump={jump}
              />
            )}
          </section>
        </>
      ) : (
        <small>
          {ui("本期没有可单独展示的合约研判。完整内容见左侧报告和原版 PDF。")}
        </small>
      )}
    </aside>
  );
}

function Paper({
  item,
  jump,
  demo,
}: {
  item: Issue;
  jump: Jump;
  demo: boolean;
}) {
  const { id, cutoff, report, caption } = item;
  const { body, plans } = splitLegacy(item.pages || []);
  const selected =
    report?.outlook.map((item) => ({
      symbol: item.symbol,
      label: base(item.symbol),
      bias: item.bias,
      item,
    })) || plans;
  return (
    <>
      <article className="paper-main">
        <div className="paper-top">
          <span>
            <Newspaper size={16} /> {id.slice(0, 10)}　{ui("· 纽约")}
          </span>
          <a href={address("digests/" + id + "/pdf", demo)} download>
            <Download size={14} />
            {ui("下载原版 PDF")}
          </a>
        </div>
        <h2>{ui(title(id))}</h2>
        <div className="paper-time">
          {ui("截至")} {et.format(cutoff)} {ui("ET / 北京")}{" "}
          {beijingDateTime(cutoff).slice(5)}　·　
          {ui(states[item.state] || "状态待核实")}
        </div>
        <div className="paper-footnote">
          {ui("截稿时的市场判断，仅供回顾。")}
          {!report &&
            ui("旧版文字从原件提取。图表按截稿前可得行情复原，原始图文见 PDF。")}
        </div>
        {report ? (
          <Native data={report} cutoff={cutoff} jump={jump} />
        ) : body.length ? (
          <TextBlocks blocks={body} cutoff={cutoff} jump={jump} />
        ) : (
          <p className="paper-plain">
            {ui(caption || "这期仅有原版 PDF，可下载阅读。")}
          </p>
        )}
      </article>
      <Plans
        items={selected}
        cutoff={cutoff}
        jump={jump}
        legacy={!report}
        charts={report?.charts || item.charts}
      />
    </>
  );
}

function selectedIssue() {
  const id =
    typeof location === "undefined"
      ? ""
      : new URLSearchParams(location.search).get("edition") || "";
  return /^\d{4}-\d{2}-\d{2}-(early|open)$/.test(id) ? id : "";
}

export default function DigestRoom({
  demo,
  jump,
}: {
  demo: boolean;
  jump: Jump;
}) {
  const [linked] = useState(selectedIssue);
  const [pinned, pin] = useState(linked);
  const [includeFirst, include] = useState(!linked);
  const [trail, setTrail] = useState<number[]>([]);
  const before = trail.at(-1);
  const query = (path: string) =>
    "intelligence/digests" +
    path +
    (demo ? (path.includes("?") ? "&" : "?") + "demo=true" : "");
  const indexPath = before != null ? "?before=" + before : "";
  const list = useFeed<Reading>(
    query(indexPath),
    60000,
    false,
    true,
    includeFirst
      ? { path: query(indexPath + (indexPath ? "&" : "?") + "opening=true") }
      : undefined,
  );
  const rows = list.value?.items || [];
  const current = pinned || rows[0]?.id;
  const embedded = list.value?.opening;
  const leading = embedded && embedded.id === current ? embedded : null;
  const issue = useFeed<Issue>(
    current ? query("/" + current) : null,
    300000,
    false,
    true,
    { seed: leading },
  );
  const entry = leading || issue.value;
  const pageError = list.error || issue.error;
  useEffect(() => {
    if (pinned || !current) return;
    pin(current);
  }, [pinned, current]);
  function change(id: string, next = trail) {
    const url = new URL(location.href);
    if (id) url.searchParams.set("edition", id);
    else url.searchParams.delete("edition");
    window.history.replaceState(null, "", url);
    if (!id) include(true);
    pin(id);
    setTrail(next);
  }
  return (
    <section className="paper-room">
      <aside className="paper-index">
        <h2>
          <CalendarDays size={16} />
          {ui("简报存档")}
        </h2>
        <div className="paper-index-list" key={before || "now"}>
          {rows.map((r) => (
            <button
              key={r.id}
              onClick={() => change(r.id)}
              aria-pressed={r.id === current}
            >
              <strong>
                {r.id.slice(5, 10)} <span>{ui(edition(r.id))}</span>
              </strong>
              <small>
                {r.id.slice(0, 4)}　{et.format(r.cutoff)} ET
              </small>
            </button>
          ))}
        </div>
        <footer>
          <button
            aria-label={ui("上一页简报")}
            disabled={!before}
            onClick={() => change("", trail.slice(0, -1))}
          >
            <ChevronLeft size={14} />
          </button>
          <span>{ui("第")} {trail.length + 1} {ui("页")}</span>
          <button
            aria-label={ui("下一页简报")}
            disabled={!list.value?.next}
            onClick={() => change("", [...trail, list.value!.next!])}
          >
            <ChevronRight size={14} />
          </button>
        </footer>
      </aside>
      {entry && entry.id === current ? (
        <Paper key={current} item={entry} demo={demo} jump={jump} />
      ) : (
        <div className="paper-empty" role="status">
          {ui(pageError ||
            (list.value && !rows.length
              ? "当前没有已生成的盘前简报。"
              : "正在打开简报…"))}
          {pageError && (
            <button onClick={() => change("", [])}>{ui("返回最新一期")}</button>
          )}
        </div>
      )}
    </section>
  );
}
