import type { Check } from "./types";

const sources = [
  ["X", "X", "X"],
  ["source/BlockBeats", "BlockBeats", "律动 BlockBeats"],
  ["source/Moves", "Moves", "市场异动与快报"],
  ["source/Jin10", "Jin10", "金十快讯"],
  ["source/Jin10/news", "Jin10/news", "金十资讯"],
  ["source/EquationNews", "EquationNews", "方程式新闻"],
];

export function sourceAlert(checks: Check[]) {
  const issues = sources.flatMap(([component, feed, name]) => {
    const check = checks.find((r) => r.component === component);
    if (!check || !["stale", "degraded", "down"].includes(check.state))
      return [];
    const limited = /\bHTTP 429\b|接口限流/.test(check.detail);
    const reason = limited
      ? "接口限流"
      : check.state === "stale"
        ? "状态过期"
        : "接收异常";
    const specific =
      feed === "BlockBeats" && /上限|额度|密钥|计数异常/.test(check.detail)
        ? check.detail.replace(/^BlockBeats\s*/, "")
        : reason;
    return [{ feed, label: name + " " + specific }];
  });
  if (!issues.length) return null;
  const first = issues[0];
  return {
    feed: first.feed,
    label: first.label + (issues.length > 1 ? " +" + (issues.length - 1) : ""),
    detail: issues.map((issue) => issue.label).join(" · ") + "。查看来源时效",
  };
}
