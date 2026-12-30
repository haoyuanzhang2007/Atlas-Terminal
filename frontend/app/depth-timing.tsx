import { ui } from "./language";
import type { StreamReport } from "./stream-timing";

function ms(n: number | null) {
  if (n === null) return "—";
  return n >= 1000 ? (n / 1000).toFixed(2) + " 秒" : Math.round(n) + " ms";
}

export function DepthTiming({ report }: { report: StreamReport }) {
  const rows = [
    ["盘口到浏览器 · 估算", report.end],
    ["Binance → 服务端", report.source],
    ["服务端接收 → 推送", report.worker],
    ["推送 → 浏览器 · 估算", report.link],
  ] as const;
  return (
    <section className="depth-times" aria-label={ui("五档盘口延迟")}>
      <div>
        <strong>{ui("高速五档 · 近 60 秒")}</strong>
        <span>
          {report.rtt == null
            ? ui("等待链路校时")
            : ui("近期最短往返 ") + ui(ms(report.rtt))}
        </span>
      </div>
      <dl>
        {rows.map(([title, row]) => (
          <div key={title} title={ui("有效样本 ") + row.count + ui(" 帧")}>
            <dt>{ui(title)}</dt>
            <dd>
              {ui(ms(row.median))} <span>{ui("中位")}</span>
            </dd>
            <dd>
              P95　{ui(ms(row.p95))} · {row.count} {ui("帧")}
            </dd>
          </div>
        ))}
      </dl>
      <p>
        {ui("单程按往返校时估算，包含浏览器接收排队。P95 表示 95% 的样本用时不超过该值。各段单独统计，分位数不能直接相加。")}
      </p>
    </section>
  );
}
