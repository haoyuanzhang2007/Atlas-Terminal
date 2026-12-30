"use client";
import { ui } from "./language";
import { useEffect } from "react";
import { LineStyle, type IPriceLine } from "lightweight-charts";
import { useFeed } from "./data";
import { fmt } from "./types";
import type { AlertPlot } from "./price-alerts";
import { labelTime } from "./time";

type Entry = {
  direction: "up" | "down";
  status: string;
  reason: string;
};
type Candidate = Entry & {
  trigger_at: number;
  valid_until: number;
  entry_low: number;
  entry_high: number;
  invalidation: number;
  reference_target: number;
  quote: number;
  space_ratio: number;
};
type Timing = {
  symbol: string;
  asof_ms: number;
  expires_ms: number;
  sides: (Entry | Candidate)[];
};

function valid(row: Entry | Candidate, time: number): row is Candidate {
  if (row.status !== "入场候选" || !("trigger_at" in row)) return false;
  const { entry_low: low, entry_high: high, invalidation: stop, reference_target: target, quote } = row;
  return (
    [low, high, stop, target, quote, row.space_ratio].every((n) => Number.isFinite(n) && n > 0) &&
    row.trigger_at <= time &&
    time < row.valid_until &&
    row.valid_until - row.trigger_at <= 30000 &&
    low <= quote &&
    quote <= high &&
    row.space_ratio >= 1.5 &&
    (row.direction === "up" ? stop < low && high < target : target < low && high < stop)
  );
}

// These ephemeral reference lines never enter the order ticket or saved drawings.
function EntrySide({
  row,
  clock,
  digits,
  plot,
  light,
}: {
  row: Entry | Candidate;
  clock: number;
  digits: number;
  plot: AlertPlot | null;
  light: boolean;
}) {
  const plan = valid(row, clock) ? row : null;
  const up = row.direction === "up";
  useEffect(() => {
    if (!plot || plot.disposed || !plan) return;
    const lines: IPriceLine[] = [];
    const line = (price: number, title: string, color: string, axisLabelVisible: boolean) => {
      lines.push(
        plot.series.createPriceLine({
          price,
          title,
          color,
          axisLabelVisible,
          lineStyle: LineStyle.Dashed,
          lineWidth: 1,
        }),
      );
    };
    const zone = light ? "#2d5aab" : "#8ab0ff";
    line(plan.entry_low, up ? "多候选" : "空候选", zone, true);
    if (plan.entry_high !== plan.entry_low) line(plan.entry_high, "", zone, false);
    line(plan.invalidation, "失效参考", light ? "#b43a52" : "#ff91a7", true);
    line(plan.reference_target, "对侧参考", light ? "#027767" : "#65d1bc", true);
    return () => {
      if (!plot.disposed) for (const marker of lines) plot.series.removePriceLine(marker);
    };
  }, [plot, plan, light, up]);
  const expired = row.status === "入场候选" && !plan;
  return (
    <div className="timing-side" data-current={!!plan}>
      <strong>
        {up ? ui("做多") : ui("做空")} · {expired ? ui("等待复核") : ui(row.status)}
      </strong>
      <p>{expired ? ui("候选已过期或数据不完整。") : ui(row.reason)}</p>
      {plan && (
        <dl>
          <dt>{ui("候选区间")}</dt>
          <dd>
            {fmt(plan.entry_low, digits)} – {fmt(plan.entry_high, digits)}
          </dd>
          <dt>{ui("止损失效参考")}</dt>
          <dd>{fmt(plan.invalidation, digits)}</dd>
          <dt>{ui("止盈对侧参考")}</dt>
          <dd>{fmt(plan.reference_target, digits)}</dd>
          <dt>{ui("空间 / 失效距离")}</dt>
          <dd>{fmt(plan.space_ratio, 2)} {ui("倍")}</dd>
          <dt>{ui("有效至")}</dt>
          <dd>{labelTime(plan.valid_until)} {ui("北京时间")}</dd>
        </dl>
      )}
    </div>
  );
}

export default function TimingGuide({
  symbol,
  clock,
  plot,
  light,
  digits,
  dataReady,
}: {
  symbol: string;
  clock: number;
  plot: AlertPlot | null;
  light: boolean;
  digits: number;
  dataReady: boolean;
}) {
  const { value, error } = useFeed<Timing>(
    dataReady ? "assistant/chart-timing?symbol=" + encodeURIComponent(symbol) : null,
    2000,
    true,
    true,
  );
  const now = Math.max(clock, value?.asof_ms || 0);
  const recent =
    dataReady &&
    !error &&
    value?.symbol === symbol &&
    clock >= value.asof_ms - 1500 &&
    now < value.expires_ms &&
    value.expires_ms <= value.asof_ms + 3500 &&
    value.sides?.length === 2;
  return (
    <section className="timing-guide" aria-label={ui("短线入场条件")}>
      <strong title={ui("根据最近 15 根已收盘分钟线、逐秒成交与最新买卖报价复核。只在信号有效时绘制参考虚线。")}>
        {ui("1 分钟入场条件")}
      </strong>
      {recent && value ? (
        <>
          {value.sides.map((row) => (
            <EntrySide key={row.direction} row={row} clock={now} digits={digits} plot={plot} light={light} />
          ))}
          <small>
            {ui("独立复核 ·")} {labelTime(value.asof_ms)}
            <br />
            {ui("图中虚线仅供观察，不会下单")}
          </small>
        </>
      ) : (
        <p>{!dataReady ? ui("图表数据不足或已过期") : ui(error || "等待新鲜行情")}</p>
      )}
    </section>
  );
}
