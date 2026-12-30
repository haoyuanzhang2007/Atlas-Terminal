"use client";
import { ui } from "./language";
import { useId, useState, type ReactNode } from "react";
const definitions: Record<string, string> = {
  ema20: "20 根连续已收盘 K 线的指数移动平均，单位 USDT。",
  sma20: "最近 20 根连续收盘价的算术平均，单位 USDT。",
  rsi14: "14 周期 Wilder 平滑涨跌幅计算的相对强弱指数，范围 0–100。",
  atr14: "14 周期 Wilder 平滑真实波幅，单位 USDT。",
  rvol20: "最近已收盘成交量除以前 20 根均量，单位为倍。",
  macd: "收盘价 EMA12 减 EMA26，单位 USDT。",
  macd_signal: "MACD 的 9 周期 EMA，单位 USDT。",
  boll_upper: "SMA20 加两倍总体标准差，单位 USDT。",
  boll_lower: "SMA20 减两倍总体标准差，单位 USDT。",
  vwap20: "20 根典型价格 (高+低+收)/3 按成交量加权，单位 USDT。",
  adx14: "14 周期 Wilder 平滑趋势强度，范围 0–100。",
  Pearson: "连续配对的一分钟对数收益率的线性相关系数，范围 −1 至 1。",
  Spearman: "相同收益窗口内，按排名计算的相关系数。相同值使用平均秩。",
  "Beta · 对照 / 基准": "对照 对 基准 的历史收益敏感度；最新一分钟留作检验。",
  "残差 Z": "最新 对照 收益减去配对回归预期，除以前窗残差标准差。",
  "止损风险 (USDT)":
    "基础资产数量 × 入场与止损距离。未计费用、滑点及跳空。",
  "总名义敞口 (USDT)":
    "人工登记仓位按有效标记价计算，分别取多空名义价值的绝对值后相加。",
  名义杠杆: "总名义敞口除以人工登记的净值。",
  "多头 / 空头 (USDT)": "按方向合计所有仓位的名义价值，各方向分别取正值。",
  "净敞口 (USDT)": "多头为正、空头为负，以最近有效标记价计算净名义价值。",
  "浮动盈亏 (USDT)": "方向 × 基础资产数量 × (标记价 − 入场价)。",
  "JetStream 待处理": "消息总线待消费及待确认数之和；超过 1000 条时标为降级。",
  较前期变化:
    "合约为滚动 24h 涨跌幅；宏观序列比较相邻观测，利率用百分点，利差用基点。",
};
export function Help({
  term,
  context = "",
  children,
}: {
  term: string;
  context?: string;
  children?: ReactNode;
}) {
  const [open, setOpen] = useState(false),
    id = useId(),
    text = definitions[term] || "";
  if (!text && !context) return <>{children || ui(term)}</>;
  return (
    <span
      className="field-help"
      tabIndex={0}
      aria-describedby={open ? id : undefined}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onKeyDown={(e) => {
        if (e.key === "Escape") setOpen(false);
      }}
    >
      {children || ui(term)}
      {open && (
        <span className="field-pop" role="tooltip" id={id}>
          {ui(text)} {ui(context)}
        </span>
      )}
    </span>
  );
}
