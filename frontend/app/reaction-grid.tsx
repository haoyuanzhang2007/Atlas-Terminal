"use client";
import { ui } from "./language";
import { useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { useFeed } from "./data";
import { beijingDateTime } from "./time";
import { type EventItem, base } from "./types";
import { agenda, eventMove } from "./event-timeline";
import { wireDuration } from "./time";
import { useReader } from "./reader-tools";

type Point = {
  state: "pending" | "missing" | "complete";
  change?: number;
  vs_primary?: number;
  volatility?: number;
};
type Grid = {
  at: number;
  start: number;
  asof: number;
  minutes: number[];
  lead_minutes?: number;
  items: {
    symbol: string;
    linked: boolean;
    basis?: string;
    after: Point[];
    before: Point;
    lead?: Point;
  }[];
};
type Jump = (symbol: string, at: number) => void;
const period = (n: number) =>
  n < 60 ? n + " 分钟" : n < 1440 ? n / 60 + " 小时" : "1 天";

function Cell({
  point,
  relative = false,
}: {
  point?: Point;
  relative?: boolean;
}) {
  const value = relative ? point?.vs_primary : point?.change;
  const valid =
    point?.state === "complete" && value != null && Number.isFinite(value);
  if (!valid)
    return (
      <td className="muted">
        {point?.state === "pending"
          ? ui("未到期")
          : relative && point?.state === "complete"
            ? ui("基准 缺测")
            : ui("缺行情")}
      </td>
    );
  return (
    <td className={value > 0 ? "pos" : value < 0 ? "neg" : ""}>
      {eventMove(value, !relative)}
    </td>
  );
}
export function ReactionGrid({
  event,
  initialReceipt = false,
  jump,
  choose,
}: {
  event: EventItem;
  initialReceipt?: boolean;
  jump: Jump;
  choose: (s: string) => void;
}) {
  const [minutes, setMinutes] = useState(15),
    [useReceipt, setReceipt] = useState(initialReceipt),
    [relative, setRelative] = useState(false);
  const { demo } = useReader();
  const query = new URLSearchParams({
    source: event.source,
    event_id: event.id,
    demo: String(demo),
  });
  const eligible =
    !agenda(event) && !!event.received && event.received >= event.published;
  const receipt = eligible && useReceipt;
  if (receipt) query.set("anchor", "received");
  const { value: grid, error } = useFeed<Grid>(
    "intelligence/reaction?" + query,
    60000,
  );
  if (!grid)
    return (
      <div className="empty">
        {ui(error || "读取各合约已收盘行情…")}
        {receipt && error && (
          <button onClick={() => setReceipt(false)}>{ui("返回发布时")}</button>
        )}
      </div>
    );
  const index = grid.minutes.indexOf(minutes);
  const points = grid.items.map((row) => ({
    ...row,
    rank:
      (relative ? row.after[index]?.vs_primary : row.after[index]?.change) ?? null,
  }));
  points.sort((a, b) =>
    a.rank === null || b.rank === null
      ? Number(a.rank === null) - Number(b.rank === null)
      : b.rank - a.rank,
  );
  const biggest = Math.max(0.01, ...points.map((p) => Math.abs(p.rank ?? 0)));
  const count = points.filter((p) => p.rank !== null).length;
  return (
    <section className="reaction-grid">
      <small>
        {event.author || event.source}　{beijingDateTime(grid.at, true)}{" "}
        {ui("北京时间")}
      </small>
      <h3>{event.ai?.summary || event.title}</h3>
      {eligible && (
        <div className="reaction-options anchor-pick" aria-label={ui("事件起算时间")}>
          <button aria-pressed={!receipt} onClick={() => setReceipt(false)}>
            {ui("发布时")}
          </button>
          <button aria-pressed={receipt} onClick={() => setReceipt(true)}>
            {ui("收录后")}
          </button>
          <small>{ui("相隔")} {ui(wireDuration(event.received! - event.published))}</small>
        </div>
      )}
      <div className="reaction-options">
        <select
          aria-label={ui("跨合约反应窗口")}
          value={minutes}
          onChange={(e) => setMinutes(Number(e.target.value))}
        >
          {grid.minutes.map((n) => (
            <option key={n} value={n}>
              {ui("事后")} {ui(period(n))}
            </option>
          ))}
        </select>
        <button aria-pressed={!relative} onClick={() => setRelative(false)}>
          {ui("涨跌幅")}
        </button>
        <button aria-pressed={relative} onClick={() => setRelative(true)}>
          {ui("相对 基准")}
        </button>
      </div>
      <p>
        {ui("从")} {beijingDateTime(grid.start).slice(5)}{" "}
        {receipt ? ui("首个完整分钟") : ui("所在分钟")}{ui("计，")}{count} / {points.length}{" "}
        {ui("份完整行情。")}
        {relative ? ui("差值按百分点计。") : ui("每列按原合约涨跌幅计。")}
      </p>
      {error && <p role="alert">{ui("数据暂未更新")}</p>}
      <table aria-label={ui("全市场事件反应")}>
        <thead>
          <tr>
            <th>{ui("合约")}</th>
            <th>
              {receipt && grid.lead_minutes
                ? ui("到达前 ") + grid.lead_minutes + ui(" 分")
                : ui("前 15 分")}
            </th>
            <th>{ui("后")} {ui(period(minutes))}</th>
            <th>{relative ? ui("差值") : ui("反应幅度")}</th>
            <th>{ui("图表")}</th>
          </tr>
        </thead>
        <tbody>
          {points.map((p) => (
            <tr key={p.symbol}>
              <td>
                <button
                  title={ui("查看 ") + base(p.symbol) + ui(" 的事件研究")}
                  onClick={() => choose(p.symbol)}
                >
                  {p.linked && <i title={p.basis || ui("研判关联")} />}
                  {base(p.symbol)}
                </button>
              </td>
              <Cell point={receipt && grid.lead_minutes ? p.lead : p.before} />
              <Cell point={p.after[index]} />
              {relative ? (
                <Cell point={p.after[index]} relative />
              ) : (
                <td>
                  {p.rank != null && (
                    <span className="reaction-bar">
                      <i
                        data-rise={p.rank >= 0}
                        style={{
                          width: (Math.abs(p.rank) * 50) / biggest + "%",
                        }}
                      />
                    </span>
                  )}
                </td>
              )}
              <td>
                <button
                  disabled={grid.at > grid.asof}
                  aria-label={ui("定位 ") + base(p.symbol) + ui(" 事件 K 线")}
                  onClick={() => jump(p.symbol, grid.at)}
                >
                  <ArrowUpRight size={15} />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>{ui("蓝点标出评级关联合约。点击合约名查看同类历史，箭头定位事件 K 线。")}</p>
      <p>
        {receipt
          ? (grid.lead_minutes
              ? "到达前一列比较发布所在分钟之前的收盘价与收录前最后一个完整分钟的收盘价。"
              : "前 15 分钟相对起算点计算。") + ui("收录后从下一个完整分钟算起。")
          : ui("比较各合约同一时间段的闭合分钟线。首分钟可能包含发布前的成交。")}
        {ui("关联和同时变动不能证明因果。")}
      </p>
    </section>
  );
}
