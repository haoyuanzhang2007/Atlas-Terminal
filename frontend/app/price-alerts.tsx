"use client";
import { ui } from "./language";
import { useEffect, useRef, useState } from "react";
import { CrosshairMode, LineStyle, type IChartApi, type ISeriesApi, type IPriceLine, type MouseEventParams } from "lightweight-charts";
import { Bell } from "lucide-react";
import { beijingDateTime } from "./time";

const statuses = {
  armed: "等待触价", queued: "已触价 · 等待 Telegram 推送", sending: "Telegram 发送中",
  accepted: "Telegram 已接收", cancelled: "已取消", failed: "Telegram 推送失败", unknown: "Telegram 回执未知",
};
const barkStatuses = {sending: "Bark 发送中", retry: "Bark 等待重试", accepted: "Bark 已接收"};
type Alert = {
  id: string; target: string; direction: "up" | "down"; state: keyof typeof statuses;
  bark_state?: keyof typeof barkStatuses | null;
  triggered_at: number | null; hit_price: string | null;
};

export type AlertPlot = {
  chart: IChartApi; series: ISeriesApi<"Candlestick"> | ISeriesApi<"Line">; disposed: boolean;
  click?: (event: MouseEventParams) => boolean;
};

export function PriceAlerts({symbol, last, plot, digits, tick, hasBars, drawing, setDrawing}: {
  symbol: string; last?: number | null; plot: AlertPlot | null; digits: number; tick: number; hasBars: boolean;
  drawing: boolean; setDrawing: (value: boolean) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [selected, setSelected] = useState("");
  const [alerts, setAlerts] = useState<Alert[] | null>(null);
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [readError, setReadError] = useState(false);
  const version = useRef(0);
  const requestID = useRef("");
  const fromChart = useRef(false);
  const path = "/api/v1/price-alerts/" + encodeURIComponent(symbol);

  useEffect(() => {
    const ctl = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let readNumber = 0;
    async function read() {
      const activeRead = ++readNumber;
      const before = version.current;
      try {
        const res = await fetch(path, {signal: ctl.signal, cache: "no-store"});
        if (!res.ok) throw Error();
        const rows: Alert[] = await res.json();
        if (!ctl.signal.aborted && before === version.current) {
          setAlerts(old => JSON.stringify(old) === JSON.stringify(rows) ? old : rows);
          setReadError(false);
        }
      } catch {
        if (!ctl.signal.aborted && activeRead===readNumber) setReadError(true);
      } finally {
        if (!ctl.signal.aborted && activeRead===readNumber) timer = setTimeout(read, 3000);
      }
    }
    void read();
    function refresh(e:Event) {
      if((e as CustomEvent<string>).detail!==symbol) return;
      clearTimeout(timer);
      version.current++;
      void read();
    }
    window.addEventListener("atlas-monitor-change",refresh);
    return () => { ctl.abort(); clearTimeout(timer);window.removeEventListener("atlas-monitor-change",refresh); };
  }, [path]);

  useEffect(() => {
    if (!plot || plot.disposed) return;
    const {series, chart} = plot;
    const active = (alerts || []).filter(a => a.state === "armed");
    const lines = active.map(a => plot.series.createPriceLine({
      price: Number(a.target), color: "#bf8523", lineWidth: 1, lineStyle: LineStyle.Dashed,
      axisLabelVisible: true, title: a.direction === "up" ? ui("预警 ≥") : ui("预警 ≤"),
    }));
    let preview: IPriceLine | undefined;
    function pointedPrice(p: MouseEventParams) {
      if (!p.point || (p.paneIndex ?? 0) !== 0 || !hasBars) return null;
      const price = series.coordinateToPrice(p.sourceEvent?.localY ?? p.point.y);
      if (price == null) return null;
      const snapped = (Math.round(price / tick) * tick).toFixed(digits);
      return Number(snapped) > 0 ? snapped : null;
    }
    function move(p: MouseEventParams) {
      const price = pointedPrice(p);
      if (!price) {
        if (preview) { series.removePriceLine(preview); preview = undefined; }
      } else if (preview) {
        preview.applyOptions({price: Number(price)});
      } else {
        preview = series.createPriceLine({price: Number(price), color: "#ba872f",
          lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: "设预警"});
      }
    }
    plot.click = p => {
      if (drawing) {
        const price = pointedPrice(p);
        if (price) {
          fromChart.current = true;
          setTarget(price);
          requestID.current = "";
          setSelected("");
          setError("");
          setDrawing(false);
          dialog.current?.showModal();
        }
        return true;
      }
      if (!p.point || (p.paneIndex ?? 0) !== 0) return false;
      const match = active.find(a => {
        const y = plot.series.priceToCoordinate(Number(a.target));
        return y != null && Math.abs(y - p.point!.y) <= 5;
      });
      if (!match) return false;
      setError("");
      setSelected(match.id);
      dialog.current?.showModal();
      dialog.current?.querySelector<HTMLElement>(`[data-alert-id="${match.id}"] button`)?.focus();
      return true;
    };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") setDrawing(false); };
    const previousMode = chart.options().crosshair.mode;
    if (drawing) {
      chart.applyOptions({crosshair: {mode: CrosshairMode.Normal}});
      chart.subscribeCrosshairMove(move);
      window.addEventListener("keydown", escape);
    }
    return () => {
      plot.click = undefined;
      window.removeEventListener("keydown", escape);
      if (plot.disposed) return;
      if (drawing) {
        chart.unsubscribeCrosshairMove(move);
        chart.applyOptions({crosshair: {mode: previousMode}});
      }
      if (preview) plot.series.removePriceLine(preview);
      for (const line of lines) plot.series.removePriceLine(line);
    };
  }, [plot, drawing, hasBars, tick, digits, alerts]);

  async function save(cancelID?: string) {
    setBusy(true);
    setError("");
    version.current++;
    try {
      const id = cancelID || (requestID.current ||= crypto.randomUUID());
      const res = await fetch(path + "/" + id, cancelID ? {method: "DELETE"} : {
        method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify({target}),
      });
      if (!res.ok) {
        const body = await res.json();
        throw Error(typeof body.detail === "string" ? body.detail : ui("请输入有效的正数价格"));
      }
      const row: Alert = await res.json();
      version.current++;
      setAlerts(old => [row, ...(old || []).filter(a => a.id !== row.id)]);
      if (!cancelID) {
        setTarget("");
        requestID.current = "";
        if (fromChart.current) dialog.current?.close();
      }
    } catch (e) {
      setError(e instanceof TypeError ? ui("连接失败，请重试") : e instanceof Error ? e.message : ui("请求失败"));
    } finally { setBusy(false); }
  }
  return <div className="price-tools">
    <button type="button" aria-pressed={drawing} disabled={!plot || !hasBars}
      onClick={() => setDrawing(!drawing)}>{drawing ? ui("取消画线") : ui("画价格预警")}</button>
    <button type="button" onClick={() => { setDrawing(false); setError(""); setSelected(""); dialog.current?.showModal(); }}>
      <Bell size={14}/> {ui("价格预警")}
    </button>
    {drawing && <small role="status">{ui("在主图点击目标价 · Esc 退出")}</small>}
    <dialog ref={dialog} className="watch-dialog price-dialog" aria-label={ui("合约价格预警")} onClose={() => { setSelected(""); fromChart.current = false; }}>
      <h2>{symbol} {ui("· 价格预警")}</h2>
      <form onSubmit={e => { e.preventDefault(); void save(); }}>
        <fieldset disabled={busy}>
          <label>{ui("目标价（USDT）")}<input type="number" step="any" min="0" required
            value={target} onChange={e => { setTarget(e.target.value); requestID.current = ""; }}/></label>
          <p>{ui("首次触价时发送至 Telegram「监控市场异动」。启用 Bark 后，终端同时发送 P0 提醒。")}</p>
          {last != null && Number.isFinite(last) && <p>{ui("最近成交价")} {last} USDT</p>}
          <button type="submit" className="watch-save" disabled={busy || !(Number(target) > 0)}>{ui("添加预警")}</button>
        </fieldset>
      </form>
      {error && <p role="alert">{ui(error)}</p>}
      <h3>{ui("本合约预警")}</h3>
      {readError && <p role="alert">{ui("列表读取失败，正在重试")}</p>}
      {alerts === null ? <p>{ui("正在读取…")}</p> : alerts.length === 0 ? <p>{ui("暂无价格预警")}</p> :
        <ul className="price-alert-list">{alerts.map(a => <li key={a.id} data-alert-id={a.id} className={selected === a.id ? "selected" : ""}>
          <div><strong>{a.direction === "up" ? "≥" : "≤"} {a.target} USDT</strong>
            <span>{ui(statuses[a.state])}</span>
            {a.bark_state && <small>{ui(barkStatuses[a.bark_state])}</small>}
            {a.triggered_at != null && <small>{ui("触发价")} {a.hit_price} · {beijingDateTime(a.triggered_at, true)} {ui("北京时间")}</small>}
          </div>
          {!a.bark_state && (a.state === "armed" || a.state === "queued") &&
            <button type="button" disabled={busy} aria-label={ui("取消预警 ") + a.target} onClick={() => void save(a.id)}>{ui("取消预警")}</button>}
        </li>)}</ul>}
      <footer><button type="button" onClick={() => dialog.current?.close()}>{ui("关闭")}</button></footer>
    </dialog>
  </div>;
}
