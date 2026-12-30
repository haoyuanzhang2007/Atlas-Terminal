export const channels = {
  all: "全部",
  activity: "持仓与量能",
  liquidation: "强平",
  whale: "巨鲸",
  notice: "交易所公告",
  wire: "渠道快报",
};
export type Kind = keyof typeof channels;
export type Entry = {
  id: string;
  title: string;
  author: string;
  kind: Kind;
  published: number;
  received: number;
  detail: string | null;
  url: string | null;
  symbols: string[];
  reason: string | null;
  score: number | null;
};
export function chartTime(e: Entry) {
  // A closed minute is stamped at its right edge. Other feeds use trade/publication time.
  return e.published - (e.kind === "activity" ? 1 : 0);
}
export function bucket(ts: number, step: number) {
  return Math.floor(ts / step) * step;
}

export function byCandle(items: Entry[], step: number) {
  const bins = new Map<number, Entry[]>();
  for (const item of items) {
    const ts = bucket(chartTime(item), step);
    const list = bins.get(ts);
    if (list) list.push(item);
    else bins.set(ts, [item]);
  }
  let peak: number | null = null;
  for (const [time, rows] of bins) {
    if (
      peak === null ||
      rows.length > bins.get(peak)!.length ||
      (rows.length === bins.get(peak)!.length && time > peak)
    )
      peak = time;
  }
  return { bins, peak };
}
// Decode only the two controlled templates in move_events.py. A changed
// template remains readable verbatim and contributes no invented amount.
function describe(e: Entry) {
  const whale =
    e.kind === "whale" &&
    e.title.match(
      / · (0x[0-9a-f]{4}…[0-9a-f]{4}) (开多|开空|平多|平空|加多|加空|减多|减空|空翻多|多翻空)约 (\d{1,3}(?:,\d{3})*) 美元$/i,
    );
  if (whale)
    return {
      action: whale[2],
      who: whale[1],
      amount: Number(whale[3].replaceAll(",", "")),
      unit: "美元",
    };
  const liq =
    e.kind === "liquidation" &&
    e.title.match(/ · (多头强平|空头强平)约 (\d{1,3}(?:,\d{3})*) USDT$/);
  if (liq)
    return {
      action: liq[1],
      who: e.author,
      amount: Number(liq[2].replaceAll(",", "")),
      unit: "USDT",
    };
  return { action: channels[e.kind], who: e.author, amount: null, unit: "" };
}
export function byAction(items: Entry[]) {
  const groups = new Map<
    string,
    {
      kind: Kind;
      name: string;
      unit: string;
      sum: number;
      rows: { item: Entry; who: string; amount: number | null }[];
    }
  >();
  for (const item of items) {
    const { action, who, amount, unit } = describe(item);
    const key = item.kind + ":" + action;
    if (!groups.has(key))
      groups.set(key, {
        kind: item.kind,
        name: action,
        unit,
        sum: 0,
        rows: [],
      });
    const group = groups.get(key)!;
    group.rows.push({ item, who, amount });
    if (amount !== null) group.sum += amount;
  }
  return [...groups.values()].sort(
    (a, b) => b.rows.length - a.rows.length || b.sum - a.sum,
  );
}

// Signs follow the change in signed position. A reversal is one fill, not two.
// Keep the legs separate so closing a short never appears as opening a long.
export const whaleSides = [
  ["开多", "加多", "减空", "平空", "空翻多"],
  ["开空", "加空", "减多", "平多", "多翻空"],
] as const;

export function whaleBalance(
  groups: ReturnType<typeof byAction>,
  partial = false,
) {
  const whales = groups.filter((g) => g.kind === "whale");
  const total = whales.reduce((n, g) => n + g.rows.length, 0);
  if (!total) return null;
  function side(names: readonly string[]) {
    const actions = names.map((name) => {
      const group = whales.find(
        (g) =>
          g.name === name &&
          g.unit === "美元" &&
          Number.isSafeInteger(g.sum) &&
          g.sum > 0,
      );
      return { name, count: group?.rows.length ?? 0, amount: group?.sum ?? 0 };
    });
    return {
      actions,
      amount: actions.reduce((n, a) => n + a.amount, 0),
      count: actions.reduce((n, a) => n + a.count, 0),
    };
  }
  const buy = side(whaleSides[0]),
    sell = side(whaleSides[1]);
  const gross = buy.amount + sell.amount,
    delta = buy.amount - sell.amount;
  const count = buy.count + sell.count;
  const buyPercent = gross
    ? Math.round((buy.amount * 1000) / gross) / 10
    : null;
  const verdict = partial
    ? "仅部分记录"
    : count !== total
      ? "数据不全"
      : count < 3
        ? "样本较少"
        : buy.amount * 100 >= gross * 55
          ? "偏多"
          : sell.amount * 100 >= gross * 55
            ? "偏空"
            : "多空均衡";
  return { total, count, buy, sell, buyPercent, delta, verdict };
}
