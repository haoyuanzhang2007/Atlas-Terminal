"use client";

import { ui } from "./language";
import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { KeyRound, LockKeyhole, RefreshCw, ShieldCheck } from "lucide-react";
import { beijingDateTime, labelTime } from "./time";
import { primarySymbol } from "./instruments";
import { disciplineChannel, disciplineRequest, dollars, portion, type Policy } from "./discipline";
import "./order-ticket.css";

type Protection = { stop: string; take: string };
type Props = {
  pickPrice?: Ref<(price: number, ts: number) => void>;
  draftInput: import("./ai-overlay").TicketDraft | null;
  consumed: () => void;
  symbol: string;
  protection: Protection;
  onProtection: (v: Protection) => void;
  clock: number;
  price: number | null;
  connected: boolean;
};
type Gate = {
  enabled: boolean;
  symbols: string[];
  max_leverage: number;
  max_percent: number;
  max_notional: string;
};
type Balance = { available: string; equity: string; asof: number };
type Side = "buy" | "sell";
type Draft = {
  symbol: string;
  side: Side;
  percent?: number | null;
  leverage: number;
  discipline_version: number;
  order_type: "market" | "limit";
  limit_price?: string | null;
  stop_loss: string;
  take_profit: string;
};
type Position = { leg: "long" | "short"; entry: string; quantity: string; revision: string };
type CloseBook = { symbol: string; pending: boolean; asof: number; positions: Position[] };
type Preview = Draft & {
  action?: "open";
  id: string;
  expires_at: number;
  quantity: string;
  reference: string;
  margin: string;
  notional: string;
  available: string;
  mode: Policy["mode"];
  budget: string;
};
type Reduction = Pick<
  Preview,
  | "id"
  | "expires_at"
  | "symbol"
  | "side"
  | "order_type"
  | "limit_price"
  | "reference"
  | "notional"
  | "quantity"
> & {
  action: "close";
  leg: Position["leg"];
  revision: string;
  percent: number;
  position_quantity: string;
  remaining: string;
};
type ExchangeOrder = {
  id: string;
  symbol: string;
  side: Side;
  order_id: string;
  order_type: Draft["order_type"];
  price: string | null;
  state: "live" | "partially_filled" | "filled" | "canceled" | "mmp_canceled";
  asof: number;
  filled: string;
  remaining: string;
  quantity: string;
  review_id?: string;
  expires_at?: number;
  cancel?: "unknown" | "requested";
};
const orderLabels = {
  live: "挂单中",
  partially_filled: "部分成交",
  filled: "全部成交",
  canceled: "已撤销",
  mmp_canceled: "已撤销",
};
type Receipt = { protection?: "confirmed" | "unverified"; id: string; status: "accepted" | "rejected" | "unknown"; order_id: string | null };
type TicketRow = Pick<Receipt, "id" | "status"> & {
  close_leg?: Position["leg"];
  dispatched: number;
  side: Side;
  order_type: Draft["order_type"];
  quantity: string;
  price: string | null;
};
const receiptLabels = { accepted: "已受理", rejected: "已拒绝", unknown: "待核实" };
const noGate: Gate = { enabled: false, symbols: [], max_leverage: 0, max_percent: 0, max_notional: "0" };
const validId = (id: string) => /^[a-f0-9]{32}$/.test(id);
const amount = (v: string) => Number(v).toLocaleString("zh-CN", { maximumFractionDigits: 6 });

class DeskError extends Error {
  constructor(
    message: string,
    readonly status = 0,
  ) {
    super(message);
  }
}

async function api<T>(path: string, token = "", body?: object): Promise<T> {
  const response = await fetch("/api/execution/" + path, {
    method: body ? "POST" : "GET",
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
    signal: AbortSignal.timeout(15000),
    ...(body && {
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
      body: JSON.stringify(body),
    }),
  });
  const result = await response.json();
  if (!response.ok)
    throw new DeskError(
      typeof result.detail === "string" ? result.detail : "请核对交易服务。",
      response.status,
    );
  return result;
}

export function OrderTicket({
  pickPrice,
  draftInput,
  consumed,
  symbol,
  protection,
  onProtection,
  clock,
  price,
  connected,
}: Props) {
  const [gate, setGate] = useState<Gate | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [rules, setRules] = useState<Policy | null>(null);
  const [serviceError, setServiceError] = useState("");
  const [token, setToken] = useState("");
  const [balance, setBalance] = useState<Balance>();
  const [orderType, setOrderType] = useState<Draft["order_type"]>("market");
  const [limit, setLimit] = useState("");
  const [side, setSide] = useState<Side>("buy");
  const [customPercent, setPercent] = useState<string | null>(null);
  const [leverage, setLeverage] = useState("1");
  const [closing, setClosing] = useState(false);
  const [closeBook, setCloseBook] = useState<CloseBook>();
  const [selectedLeg, setSelectedLeg] = useState<Position["leg"]>();
  const [reduction, setReduction] = useState("25");
  const currentLeg = closeBook?.positions.find((row) => row.leg === selectedLeg);
  const [plan, setPlan] = useState<Preview | Reduction>();
  const [receipt, setReceipt] = useState<Receipt>();
  const [query, setQuery] = useState("");
  const [recent, setRecent] = useState<TicketRow[]>();
  const [exchangeOrder, setExchangeOrder] = useState<ExchangeOrder>();
  const [reviewCancel, setReviewCancel] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  useEffect(() => {
    if (!draftInput || draftInput.symbol !== symbol) return;
    consumed();
    if (busy || plan || receipt?.status === "unknown") {
      setError("当前委托待处理，未覆盖。");
      return;
    }
    setClosing(false);
    setSide(draftInput.side);
    setOrderType(draftInput.limit ? "limit" : "market");
    setLimit(draftInput.limit || "");
    setToken("");
    onProtection({ stop: draftInput.stop, take: draftInput.take });
  }, [draftInput]);
  const sending = useRef(false);
  const version = useRef(0);
  const key = "atlas.lastTicket." + symbol;
  const online = connected && !!price && price > 0;
  useImperativeHandle(pickPrice, () => (px, ts) => {
    if (busy || sending.current || plan || reviewCancel || receipt?.status === "unknown") {
      setError("当前委托待处理，未覆盖价格。");
      return;
    }
    if (!online || !Number.isFinite(px) || px<=0 || !Number.isFinite(ts) || clock-ts < -1000 || clock-ts >= 2500) {
      setError("报价已过期，请重新选取盘口价。");
      return;
    }
    setError("");
    setOrderType("limit");
    setLimit(String(px));
  });
  const rule = rules?.enabled ? rules : null;
  const fixed = rule?.mode === "fixed";
  const fixedAmount = fixed ? portion(rule) : "";
  const ruleLeverage = rule && (symbol === primarySymbol ? rule.primary_leverage : rule.other_leverage);
  const maxLeverage = Math.min(ruleLeverage ?? 125, gate?.enabled ? gate.max_leverage : 125);
  const maxPercent = Math.min(
    rule?.mode === "percent" ? rule.percent : 100,
    gate?.enabled ? gate.max_percent : 100,
  );
  const percent = customPercent ?? String(rule?.mode === "percent" ? maxPercent : Math.min(1, maxPercent));
  const enabled =
    gate?.enabled && gate.symbols.includes(symbol) && rules?.live && (closing || !rule || rule.active);
  const allowance = balance && gate?.enabled ? (Number(balance.available) * maxPercent) / 100 : null;
  const tooLarge = fixed && allowance != null && Number(fixedAmount) > allowance;
  const canRead = !!gate?.enabled && !!token && !busy;
  const direction = closing ? (selectedLeg === "short" ? "平空" : "平多") : side === "buy" ? "开多" : "开空";
  const seconds = plan ? Math.min(30, Math.max(0, Math.ceil((plan.expires_at - clock) / 1000))) : 0;
  const draft: Draft = {
    symbol,
    side,
    order_type: orderType,
    limit_price: orderType === "limit" ? limit : null,
    discipline_version: rules?.version ?? 0,
    ...(fixed ? {} : { percent: Number(percent) }),
    leverage: Number(leverage),
    stop_loss: protection.stop,
    take_profit: protection.take,
  };
  const within =
    (fixed ? !!fixedAmount && !tooLarge : Number(percent) > 0 && Number(percent) <= maxPercent) &&
    Number.isInteger(draft.leverage) &&
    draft.leverage > 0 &&
    draft.leverage <= maxLeverage;
  const validPrices =
    (orderType === "market" || Number(limit) > 0) &&
    Number(protection.stop) > 0 &&
    Number(protection.take) > 0;
  const canReduce =
    !!currentLeg &&
    !closeBook?.pending &&
    Number(reduction) > 0 &&
    Number(reduction) <= 100 &&
    (orderType === "market" || Number(limit) > 0);
  const canPreview =
    canRead &&
    enabled &&
    online &&
    receipt?.status !== "unknown" &&
    (closing ? canReduce : within && validPrices);

  useEffect(() => {
    const controller = new AbortController();
    setGate(null);
    setRules(null);
    setServiceError("");
    Promise.allSettled([api<Gate>("status"), disciplineRequest(undefined, "", controller.signal)]).then(
      ([status, policy]) => {
        if (controller.signal.aborted) return;
        const value = status.status === "fulfilled" ? status.value : null;
        const current = policy.status === "fulfilled" ? policy.value : null;
        setRules(current);
        if (
          !value ||
          typeof value.enabled !== "boolean" ||
          !Array.isArray(value.symbols) ||
          (value.enabled &&
            (!(value.max_percent > 0 && value.max_percent <= 100) ||
              !Number.isInteger(value.max_leverage) ||
              !(value.max_leverage > 0 && value.max_leverage <= 125) ||
              !(Number(value.max_notional) > 0)))
        ) {
          setGate(noGate);
          setServiceError("交易服务不可用，请检查连接后刷新。");
        } else {
          setGate(value);
          if (!current || current.live !== value.enabled) setServiceError("未核实开仓纪律，请刷新交易状态。");
          else if (current.live && current.enabled && !current.active)
            setServiceError("交易配置已变化，请在仓位与纪律重新授权。");
        }
      },
    );
    return () => controller.abort();
  }, [refresh]);
  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") return;
    const channel = new BroadcastChannel(disciplineChannel);
    channel.onmessage = () => setRefresh((n) => n + 1);
    return () => channel.close();
  }, []);
  useEffect(() => {
    try {
      const id = sessionStorage.getItem(key);
      if (id && validId(id)) setQuery(id);
    } catch {
      /* 手动输入回执编号仍可用 */
    }
  }, [key]);
  useEffect(() => {
    version.current++;
    setPlan(undefined);
    setError("");
  }, [
    symbol,
    side,
    orderType,
    limit,
    percent,
    leverage,
    protection.stop,
    protection.take,
    token,
    online,
    refresh,
    rules,
    closing,
    selectedLeg,
    reduction,
    closeBook,
  ]);
  useEffect(() => {
    setBalance(undefined);
    setSelectedLeg(undefined);
    setCloseBook(undefined);
    setRecent(undefined);
    setReceipt((previous) => (previous?.status === "unknown" ? previous : undefined));
  }, [token, symbol, refresh]);

  useEffect(() => {
    setExchangeOrder(undefined);
    setReviewCancel(false);
  }, [receipt, token, symbol, query]);
  async function checkOrder(cancel = false) {
    const id = receipt?.id;
    if (!canRead || !id || sending.current || receipt?.status !== "accepted") return;
    const current = exchangeOrder;
    if (
      cancel &&
      (!reviewCancel ||
        !current?.review_id ||
        current.id !== id ||
        current.symbol !== symbol ||
        (current.expires_at || 0) <= Date.now())
    )
      return;
    const start = version.current;
    sending.current = true;
    setBusy(cancel ? "cancel" : "status");
    setReviewCancel(false);
    setError("");
    try {
      if (cancel) {
        setExchangeOrder(undefined);
        const reply = await api<{ id: string; cancel: "unknown" | "requested" }>("cancel", token, {
          id,
          review_id: current!.review_id,
          confirm: true,
        });
        if (reply.id !== id || !["unknown", "requested"].includes(reply.cancel)) throw Error();
        if (version.current === start)
          setExchangeOrder({ ...current!, review_id: undefined, cancel: reply.cancel });
      } else {
        const row = await api<ExchangeOrder>("order-status", token, { id });
        if (
          row.id !== id ||
          row.symbol !== symbol ||
          row.order_id !== receipt.order_id ||
          !Object.hasOwn(orderLabels, row.state) ||
          ![row.filled, row.remaining, row.quantity].every((n) => Number.isFinite(+n) && +n >= 0)
        )
          throw new DeskError("状态与当前合约或委托不匹配。");
        if (version.current === start) setExchangeOrder(row);
      }
    } catch (e) {
      setExchangeOrder(undefined);
      setError(
        e instanceof DeskError
          ? e.message
          : cancel
            ? "撤单回执未知，请先查询订单状态。"
            : "未能核实订单状态。",
      );
    } finally {
      sending.current = false;
      setBusy("");
    }
  }

  async function run(
    op: "close-positions" | "balance" | "preview" | "confirm" | "receipt" | "receipts",
    selected?: string,
  ) {
    if (!canRead || sending.current) return;
    if (op === "preview" && !canPreview) return;
    const id = op === "confirm" ? plan?.id || "" : selected || query;
    if (op === "confirm" && (!plan || !canPreview || plan.expires_at <= Date.now() || !seconds)) return;
    const start = version.current;
    sending.current = true;
    setBusy(op);
    setError("");
    try {
      if (op === "close-positions") {
        const data = await api<CloseBook>(op, token, { symbol });
        if (
          data.symbol !== symbol ||
          typeof data.pending !== "boolean" ||
          !Number.isFinite(data.asof) ||
          !Array.isArray(data.positions) ||
          data.positions.length > 2 ||
          new Set(data.positions.map((p) => p.leg)).size !== data.positions.length ||
          data.positions.some(
            (p) =>
              !["long", "short"].includes(p.leg) ||
              !/^[0-9a-f]{64}$/.test(p.revision) ||
              ![p.entry, p.quantity].every((n) => Number.isFinite(+n) && +n > 0),
          )
        )
          throw new DeskError("逐仓数量或方向不完整，请重新核对。");
        if (version.current === start) {
          setSelectedLeg(undefined);
          setCloseBook(data);
        }
      } else if (op === "receipts") {
        const data = await api<{ symbol: string; items: TicketRow[] }>(op, token, { symbol });
        if (
          data.symbol !== symbol ||
          !Array.isArray(data.items) ||
          data.items.length > 20 ||
          data.items.some(
            (row) =>
              !validId(row.id) ||
              !Object.hasOwn(receiptLabels, row.status) ||
              !["buy", "sell"].includes(row.side) ||
              !["market", "limit"].includes(row.order_type) ||
              !(Number(row.quantity) > 0) ||
              !Number.isFinite(row.dispatched),
          )
        ) {
          throw new DeskError("委托记录与当前合约不匹配。");
        }
        if (version.current === start) setRecent(data.items);
      } else if (op === "balance") {
        const data = await api<Balance>(op, token, {});
        if (
          ![data.available, data.equity, data.asof].every((v) => v != null && Number.isFinite(Number(v))) ||
          Number(data.available) < 0
        )
          throw new DeskError("余额不完整，请重新读取。");
        if (version.current === start) setBalance(data);
      } else if (op === "preview" && closing && currentLeg) {
        const intent = {
          symbol,
          leg: currentLeg.leg,
          revision: currentLeg.revision,
          order_type: orderType,
          limit_price: draft.limit_price,
          percent: Number(reduction),
        };
        const data = await api<Reduction>("close-preview", token, intent);
        if (
          !validId(data.id) ||
          data.action !== "close" ||
          data.symbol !== symbol ||
          data.leg !== currentLeg.leg ||
          data.side !== (currentLeg.leg === "long" ? "sell" : "buy") ||
          data.revision !== currentLeg.revision ||
          data.percent !== intent.percent ||
          data.order_type !== orderType ||
          data.limit_price !== intent.limit_price ||
          data.position_quantity !== currentLeg.quantity ||
          data.expires_at <= Date.now() ||
          ![data.reference, data.quantity, data.notional, data.expires_at].every(
            (n) => Number.isFinite(+n) && +n > 0,
          ) ||
          !Number.isFinite(+data.remaining) ||
          +data.remaining < 0 ||
          +data.quantity > +currentLeg.quantity ||
          Math.abs(+data.quantity + +data.remaining - +currentLeg.quantity) > 1e-8 ||
          +data.notional > Number(gate?.max_notional)
        )
          throw new DeskError("平仓预览不完整，请重新核对。");
        if (version.current === start) {
          setReceipt(undefined);
          setPlan(data);
        }
      } else if (op === "preview" && !closing) {
        const data = await api<Preview>(op, token, draft);
        if (
          !validId(data.id) ||
          data.symbol !== symbol ||
          data.side !== side ||
          data.order_type !== orderType ||
          data.limit_price !== draft.limit_price ||
          data.leverage !== draft.leverage ||
          data.discipline_version !== draft.discipline_version ||
          (fixed
            ? data.mode !== "fixed" || data.percent !== null || data.budget !== fixedAmount
            : data.mode !== "percent" || data.percent !== draft.percent) ||
          !(data.expires_at > Date.now()) ||
          ![
            data.reference,
            data.quantity,
            data.take_profit,
            data.budget,
            data.available,
            data.stop_loss,
            data.notional,
            data.margin,
          ].every((v) => Number.isFinite(+v) && +v > 0) ||
          Number(data.budget) > Number(data.available) ||
          Number(data.margin) > Number(data.budget) ||
          Number(data.notional) > Number(gate?.max_notional)
        )
          throw new DeskError("预览不完整或已过期，请重新核对。");
        if (version.current === start) {
          setReceipt(undefined);
          setPlan(data);
        }
      } else {
        if (!validId(id)) throw new DeskError("请核对 32 位回执编号。");
        if (op === "confirm") {
          setPlan(undefined);
          setQuery(id);
          setReceipt({ id, status: "unknown", order_id: null });
          try {
            sessionStorage.setItem(key, id);
          } catch {
            /* 回执区保留编号 */
          }
        }
        const endpoint = op === "confirm" && plan?.action === "close" ? "close-confirm" : op;
        const data = await api<Receipt>(endpoint, token, op === "confirm" ? { id, confirm: true } : { id });
        if (
          data.id !== id ||
          !["accepted", "rejected", "unknown"].includes(data.status) ||
          (data.status === "accepted" && !data.order_id)
        )
          throw new Error();
        setRecent(undefined);
        setQuery(id);
        setReceipt(data);
      }
    } catch (e) {
      if (op === "close-positions") {
        setCloseBook(undefined);
        setSelectedLeg(undefined);
      }
      if (op === "confirm" && e instanceof DeskError) {
        // A preflight refusal can be corrected. A transport failure stays uncertain.
        if (e.status >= 400 && e.status < 500) setReceipt(undefined);
      }
      setError(
        e instanceof DeskError
          ? e.message
          : op === "confirm"
            ? "回执中断，请先查询并在 Binance 核对，勿重发。"
            : "交易服务连接中断，请检查隧道。",
      );
    } finally {
      if (op === "confirm") {
        setBalance(undefined);
        setSelectedLeg(undefined);
        setCloseBook(undefined);
      }
      sending.current = false;
      setBusy("");
    }
  }

  return (
    <section className="order-ticket" aria-label={ui("逐仓委托")}>
      <div className="ot-head">
        <b>{ui(symbol.replace(/USDT$/, ""))} {ui("逐仓")}</b>
        <span>{gate === null ? ui("检查中") : enabled ? ui("实盘") : ui("仅草稿")}</span>
        <button
          title={ui("刷新交易状态")}
          aria-label={ui("刷新交易状态")}
          disabled={!!busy}
          onClick={() => setRefresh((n) => n + 1)}
        >
          <RefreshCw size={13} />
        </button>
      </div>
      {gate && !enabled && (
        <p className="ot-note">
          <LockKeyhole size={13} />
          {ui(serviceError || (gate.enabled ? "合约未在白名单内" : "交易服务未启用"))}
        </p>
      )}
      {gate?.enabled && !plan && (
        <>
          <div className="ot-unlock">
            <KeyRound size={13} />
            <input
              aria-label={ui("交易口令")}
              type="password"
              autoComplete="new-password"
              placeholder={ui("独立交易口令")}
              value={token}
              disabled={!!busy}
              onChange={(e) => {
                setToken(e.target.value);
                setCloseBook(undefined);
                setSelectedLeg(undefined);
                setBalance(undefined);
                setRecent(undefined);
                setReceipt((previous) => (previous?.status === "unknown" ? previous : undefined));
                setExchangeOrder(undefined);
                setReviewCancel(false);
              }}
            />
            <button disabled={!canRead} onClick={() => run("balance")}>
              {busy === "balance" ? ui("读取中") : ui("读取余额")}
            </button>
          </div>
          {balance && (
            <dl>
              <dt>{ui("权益")}</dt>
              <dd>{amount(balance.equity)} USDT</dd>
              <dt>{ui("可用")}</dt>
              <dd>{amount(balance.available)} USDT</dd>
              {allowance != null && (
                <>
                  <dt>{ui("比例限额")}</dt>
                  <dd>{amount(String(allowance))} USDT</dd>
                </>
              )}
              <dt>{ui("北京时间")}</dt>
              <dd>{labelTime(balance.asof)}</dd>
            </dl>
          )}
        </>
      )}
      {!plan ? (
        <>
          <div className="ot-mode">
            {["开仓", "平仓"].map((s, i) => (
              <button
                key={s}
                type="button"
                disabled={!!busy}
                aria-pressed={closing === !!i}
                onClick={() => {
                  if (closing === !!i) return;
                  setClosing(!!i);
                  setSelectedLeg(undefined);
                  setCloseBook(undefined);
                  setOrderType("market");
                  setLimit("");
                }}
              >
                {ui(s)}
              </button>
            ))}
          </div>
          {closing ? (
            <div className="ot-reduce">
              <button type="button" disabled={!canRead} onClick={() => run("close-positions")}>
                {busy === "close-positions" ? ui("正在核对…") : ui("读取逐仓持仓")}
              </button>
              {!token && <p>{ui("输入独立交易口令后读取本合约持仓。")}</p>}
              {closeBook && (
                <>
                  <p>
                    {labelTime(closeBook.asof)}　
                    {closeBook.pending
                      ? ui("存在普通挂单，请先核对。")
                      : closeBook.positions.length
                        ? ui("请选择平仓方向")
                        : ui("没有本合约的逐仓持仓")}
                  </p>
                  {closeBook.positions.map((pos) => (
                    <button
                      type="button"
                      key={pos.leg}
                      disabled={!!busy || closeBook.pending}
                      aria-pressed={selectedLeg === pos.leg}
                      onClick={() => setSelectedLeg(pos.leg)}
                    >
                      {pos.leg === "long" ? ui("平多") : ui("平空")}　{pos.quantity} {ui(symbol.replace(/USDT$/, ""))}　{ui("均价")} {pos.entry}
                    </button>
                  ))}
                </>
              )}
              {currentLeg && (
                <>
                  <label>
                    {ui("平仓比例 · %")}
                    <input
                      type="number"
                      aria-label={ui("平仓比例")}
                      value={reduction}
                      min="0.01"
                      max="100"
                      disabled={!!busy}
                      onChange={(e) => setReduction(e.target.value)}
                    />
                  </label>
                  <div className="ot-scale">
                    {["25", "50", "75", "100"].map((n) => (
                      <button
                        type="button"
                        key={n}
                        disabled={!!busy}
                        aria-pressed={reduction === n}
                        onClick={() => setReduction(n)}
                      >
                        {ui(n)}%
                      </button>
                    ))}
                  </div>
                </>
              )}
            </div>
          ) : (
            <div className="ot-side">
              {(["buy", "sell"] as const).map((s) => (
                <button key={s} aria-pressed={side === s} disabled={!!busy} onClick={() => setSide(s)}>
                  {s === "buy" ? ui("开多") : ui("开空")}
                </button>
              ))}
            </div>
          )}
          <div className="ot-side ot-kind" role="group" aria-label={ui("委托类型")}>
            {(["market", "limit"] as const).map((t) => (
              <button
                key={t}
                disabled={!!busy}
                aria-pressed={orderType === t}
                onClick={() => setOrderType(t)}
              >
                {t === "market" ? ui("市价") : ui("限价")}
              </button>
            ))}
          </div>
          {orderType === "limit" && (
            <>
              <div className="ot-limit">
                <label htmlFor="atlas-limit-price">{ui("委托价 · USDT")}</label>
                <button type="button" disabled={!online || !!busy} onClick={() => setLimit(String(price))}>
                  {ui("填入最新价")}
                </button>
                <input
                  id="atlas-limit-price"
                  aria-label={ui("委托价")}
                  inputMode="decimal"
                  placeholder={ui("手动输入或点选盘口价")}
                  disabled={!!busy}
                  value={limit}
                  onChange={(e) => setLimit(e.target.value.trim())}
                />
              </div>
              <p>{ui("限价可能立即成交。未成交部分会挂单。")}{!closing && ui("部分成交时附带保护尚未生效。")}</p>
            </>
          )}
          {closing ? (
            <p>{ui("仅减少所选逐仓持仓，数量按最小步长向下取整。无需改杠杆。成交后核对剩余持仓与原保护单。")}</p>
          ) : (
            <>
              {rules && (
                <div className="ot-policy">
                  <strong>{fixed ? ui("固定分份") : rule ? ui("比例纪律") : ui("自选比例")}</strong>
                  <a href="/risk/" target="_blank" rel="noreferrer">
                    {ui("开仓纪律 ↗")}
                  </a>
                  {fixed && (
                    <p>
                      {ui(dollars(rule.capital))} ÷ {rule.parts} {ui("份，预算不随盈亏调整。")}
                    </p>
                  )}
                  {!fixed && rule && <p>{ui("每笔最多使用可用余额的")} {rule.percent}{ui("%，可调低。")}</p>}
                </div>
              )}
              <div className="ot-fields">
                {fixed ? (
                  <div className="ot-fixed">
                    {ui("每笔预算")}
                    <strong>
                      {ui(dollars(fixedAmount))} <small>USDT</small>
                    </strong>
                  </div>
                ) : (
                  <label>
                    {ui("可用比例")}
                    <div>
                      <input
                        type="number"
                        aria-label={ui("可用比例")}
                        value={percent}
                        min="0.01"
                        max={maxPercent}
                        step="any"
                        disabled={!!busy}
                        onChange={(e) => setPercent(e.target.value)}
                      />
                      %
                    </div>
                  </label>
                )}
                <label>
                  {ui("逐仓杠杆")}
                  <div>
                    <input
                      type="number"
                      aria-label={ui("逐仓杠杆")}
                      value={leverage}
                      min="1"
                      max={maxLeverage}
                      disabled={!!busy}
                      onChange={(e) => setLeverage(e.target.value)}
                    />
                    ×
                  </div>
                </label>
              </div>
              {!fixed && (
                <div className="ot-steps">
                  {[1, 5, 10, 25, 50].map((p) => (
                    <button
                      key={p}
                      aria-pressed={Number(percent) === p}
                      disabled={!!busy || p > maxPercent}
                      onClick={() => setPercent(String(p))}
                    >
                      {p}%
                    </button>
                  ))}
                </div>
              )}
              {tooLarge && <p className="ot-invalid">{ui("可用额度不足一份，请刷新余额或修改开仓纪律。")}</p>}
              {!within && !tooLarge && <p className="ot-invalid">{ui("请核对")}{fixed ? "" : ui("比例与")}{ui("杠杆上限。")}</p>}
              <div className="ot-fields">
                {(["stop", "take"] as const).map((k) => (
                  <label key={k} className={k === "stop" ? "neg" : "pos"}>
                    {k === "stop" ? ui("止损") : ui("止盈")}
                    <div>
                      <input
                        aria-label={k === "stop" ? ui("止损价") : ui("止盈价")}
                        value={protection[k]}
                        placeholder={ui("图上画线")}
                        disabled={!!busy}
                        onChange={(e) => {
                          if (/^\d{0,14}(\.\d{0,18})?$/.test(e.target.value))
                            onProtection({ ...protection, [k]: e.target.value });
                        }}
                      />
                    </div>
                  </label>
                ))}
              </div>
              {(gate?.enabled || rule) && (
                <p className="ot-limits">
                  {ui("杠杆上限")} {maxLeverage}×{!fixed || gate?.enabled ? ui("　可用上限 ") + maxPercent + "%" : ""}
                  {gate?.enabled && (
                    <>
                      <br />
                      {ui("单笔名义额上限")} {amount(gate.max_notional)} USDT
                    </>
                  )}
                </p>
              )}
              <p>{online ? ui("标记价触发止盈止损，触发后市价执行。") : ui("等待实时行情，暂不可提交。")}</p>
            </>
          )}
          <button className="ot-action" disabled={!canPreview} onClick={() => run("preview")}>
            {busy === "preview" ? ui("核对中…") : closing ? ui("预览平仓") : ui("预览委托")}
          </button>
        </>
      ) : (
        <div className="ot-review">
          <b>
            <ShieldCheck size={15} />
            {ui("确认")}{ui(direction)}　{plan.action === "close" ? ui("只减仓") : ui(plan.leverage + "×")}
          </b>
          <dl>
            <dt>{ui("合约")}</dt>
            <dd>{plan.symbol}</dd>
            <dt>{ui("委托方式")}</dt>
            <dd>{plan.order_type === "limit" ? ui("限价 ") + plan.limit_price : ui("市价")}</dd>
            <dt>{ui("盘口参考")}</dt>
            <dd>{ui(plan.reference)}</dd>
            {plan.action === "close" ? (
              <>
                <dt>{ui("当前逐仓")}</dt>
                <dd>{ui(plan.position_quantity)} {ui(symbol.replace(/USDT$/, ""))}</dd>
                <dt>{ui("平仓比例")}</dt>
                <dd>{plan.percent}%</dd>
                <dt>{ui("本次平仓")}</dt>
                <dd>{plan.quantity} {ui(symbol.replace(/USDT$/, ""))}</dd>
                <dt>{ui("全部成交后剩余")}</dt>
                <dd>{ui(plan.remaining)} {ui(symbol.replace(/USDT$/, ""))}</dd>
                <dt>{ui("名义金额")}</dt>
                <dd>{amount(plan.notional)} USDT</dd>
              </>
            ) : (
              <>
                <dt>{ui("可用余额")}</dt>
                <dd>{amount(plan.available)} USDT</dd>
                <dt>{ui("开仓方式")}</dt>
                <dd>{plan.mode === "fixed" ? ui("固定分份") : ui("可用余额 ") + plan.percent + "%"}</dd>
                <dt>{ui("保证金预算")}</dt>
                <dd>{ui(dollars(plan.budget))} USDT</dd>
                <dt>{ui("数量")}</dt>
                <dd>{plan.quantity} {ui(symbol.replace(/USDT$/, ""))}</dd>
                <dt>{ui("名义金额")}</dt>
                <dd>{amount(plan.notional)} USDT</dd>
                <dt>{ui("预计保证金")}</dt>
                <dd>{amount(plan.margin)} USDT</dd>
                <dt>{ui("止损")}</dt>
                <dd className="neg">{ui(plan.stop_loss)}</dd>
                <dt>{ui("止盈")}</dt>
                <dd className="pos">{ui(plan.take_profit)}</dd>
              </>
            )}
          </dl>
          <p>
            {plan.action === "close"
              ? ui("仅减仓，成交后请再核对原保护单。")
              : ui("确认会设置逐仓和杠杆。主单受理后依次提交止损、止盈全平条件单。三笔独立，请核对保护和残单。")}
            {plan.order_type === "limit" ? ui("未成交部分将挂单。") : ui("市价可能滑点。")}
          </p>
          <button className="ot-action" disabled={!canPreview || !seconds} onClick={() => run("confirm")}>
            {seconds ? ui("确认实盘") + ui(direction) : ui("预览已过期")}
          </button>
          <button onClick={() => setPlan(undefined)}>{ui("修改委托")}</button>
          <span>{seconds} {ui("秒")}</span>
        </div>
      )}
      <div aria-live="polite">
        {busy === "confirm" ? (
          <p>{ui("正在提交，请勿重复操作。")}</p>
        ) : (
          receipt && (
            <div className="ot-result">
              <strong>
                {receipt.status === "unknown"
                  ? ui("主单或保护单待核实，立即在币安核对持仓与止损，勿重发")
                  : receipt.status === "accepted"
                    ? receipt.protection === "unverified" ? ui("主单已受理，保护单未核实！立即在币安检查止损、止盈和仓位。") : ui("已受理，请核对成交与保护单")
                    : ui("已拒绝，请核对杠杆")}
              </strong>
              {token && receipt.order_id && <p>{ui("订单号")} {ui(receipt.order_id)}</p>}
              <p>{receipt.id}</p>
              {receipt.status === "accepted" && !plan && (
                <>
                  <button type="button" disabled={!canRead} onClick={() => checkOrder()}>
                    {ui("查询成交与挂单")}
                  </button>
                  {exchangeOrder && (
                    <div className="ot-live">
                      <strong>
                        {ui(orderLabels[exchangeOrder.state])} · {exchangeOrder.side === "buy" ? ui("买入") : ui("卖出")}
                        {exchangeOrder.price && " @ " + exchangeOrder.price}
                      </strong>
                      <span>
                        {ui("已成交")} {ui(exchangeOrder.filled)} / {exchangeOrder.quantity} {ui(symbol.replace(/USDT$/, ""))}
                      </span>
                      {exchangeOrder.cancel && ["live", "partially_filled"].includes(exchangeOrder.state) && (
                        <p>
                          {exchangeOrder.cancel === "unknown" ? ui("撤单回执未知") : ui("撤单请求已受理")}
                          {ui("，请再次查询最终状态。")}
                        </p>
                      )}
                      {exchangeOrder.state !== "filled" && Number(exchangeOrder.filled) > 0 && (
                        <p>{ui("撤单只影响剩余数量。已成交部分请单独核对持仓和保护单。")}</p>
                      )}
                      {exchangeOrder.review_id &&
                        (reviewCancel ? (
                          <>
                            <span>
                              {ui("确认撤销")} {ui(symbol.replace(/USDT$/, ""))} {ui("剩余")} {ui(exchangeOrder.remaining)} {ui("单位限价单？")}
                            </span>
                            <button
                              disabled={!canRead || (exchangeOrder.expires_at || 0) <= clock}
                              className="neg"
                              onClick={() => checkOrder(true)}
                            >
                              {ui("确认撤销余量")}
                            </button>
                            <button onClick={() => setReviewCancel(false)}>{ui("保留委托")}</button>
                          </>
                        ) : (
                          <button
                            disabled={!canRead || (exchangeOrder.expires_at || 0) <= clock}
                            onClick={() => setReviewCancel(true)}
                          >
                            {(exchangeOrder.expires_at || 0) <= clock ? ui("已过期，请重新查询") : ui("撤销剩余委托")}
                          </button>
                        ))}
                    </div>
                  )}
                </>
              )}
            </div>
          )
        )}
        {error && <p role="alert">{ui(error)}</p>}
      </div>
      {gate?.enabled && !plan && (
        <div className="ot-unlock">
          <input
            aria-label={ui("回执编号")}
            placeholder={ui("回执编号")}
            value={token || receipt?.status === "unknown" ? query : ""}
            disabled={!token || !!busy}
            onChange={(e) => setQuery(e.target.value.trim())}
          />
          <button disabled={!canRead || !validId(query)} onClick={() => run("receipt")}>
            {ui("查询回执")}
          </button>
        </div>
      )}
      {gate?.enabled && !plan && (
        <div className="ot-recent">
          <button
            type="button"
            disabled={!canRead}
            aria-expanded={!!recent}
            onClick={() => (recent ? setRecent(undefined) : run("receipts"))}
          >
            {busy === "receipts" ? ui("正在核对…") : recent ? ui("收起委托记录") : ui("最近委托")}
          </button>
          {recent && (
            <div>
              <p>
                {recent.length ? ui("当前合约最近 20 笔本地回执，点击核对") : ui("当前账户在本终端没有该合约的委托")}
              </p>
              {recent.map((row) => (
                <button type="button" disabled={!canRead} key={row.id} onClick={() => run("receipt", row.id)}>
                  <span>
                    {beijingDateTime(row.dispatched).slice(5)}　{ui(receiptLabels[row.status])}
                  </span>
                  <span>
                    {row.close_leg
                      ? row.close_leg === "long"
                        ? ui("平多")
                        : ui("平空")
                      : row.side === "buy"
                        ? ui("开多")
                        : ui("开空")}{" "}
                    {row.quantity} {ui(symbol.replace(/USDT$/, ""))} · {row.order_type === "limit" ? ui("限价 ") + row.price : ui("市价")}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
