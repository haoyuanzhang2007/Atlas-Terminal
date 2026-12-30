"use client";
import { ui } from "./language";
import { useEffect, useRef, useState } from "react";
import { BellRing } from "lucide-react";
import { beijingDateTime, parseBeijingInput } from "./time";

const labels = { up: "看涨", down: "看跌", either: "只看大波动" };
type Intent = keyof typeof labels;
type Watch = { intent: Intent; level: number | null; until_ms: number | null; revision: number };
type Snapshot = { watch: Watch | null; latest?: {detail: string} | null };

export function ContractWatch({ symbol }: { symbol: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [data, setData] = useState<Snapshot | null>(null);
  const [intent, setIntent] = useState<Intent>("either");
  const [level, setLevel] = useState("");
  const [until, setUntil] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const version = useRef(0);
  const editingRevision = useRef(0);
  const path = "/api/v1/watches/" + encodeURIComponent(symbol);

  useEffect(() => {
    const ctl = new AbortController();
    async function read() {
      const before = version.current;
      try {
        const res = await fetch(path, {signal: ctl.signal, cache: "no-store"});
        if (!res.ok) throw Error();
        const snapshot: Snapshot = await res.json();
        if (!ctl.signal.aborted && before === version.current) setData(snapshot);
      } catch {
        if (!ctl.signal.aborted && before === version.current) setError("监控设置读取失败");
      }
    }
    void read();
    const timer = setInterval(read, 5000);
    function refresh(e:Event) {
      if((e as CustomEvent<string>).detail!==symbol) return;
      version.current++;
      void read();
    }
    window.addEventListener("atlas-monitor-change",refresh);
    return () => { ctl.abort(); clearInterval(timer); window.removeEventListener("atlas-monitor-change",refresh); };
  }, [path]);

  function open() {
    const w = data?.watch;
    editingRevision.current = w?.revision ?? 0;
    setIntent(w?.intent ?? "either");
    setLevel(w?.level == null ? "" : String(w.level));
    setUntil(w?.until_ms ? beijingDateTime(w.until_ms).replace(" ", "T") : "");
    setError(data ? "" : "正在读取监控设置");
    dialog.current?.showModal();
  }
  async function save(remove: boolean) {
    const end = until ? parseBeijingInput(until) : null;
    if (!remove && end != null && !(end > Date.now())) {
      setError("请选择未来的北京时间");
      return;
    }
    setBusy(true);
    version.current++;
    try {
      const res = await fetch(remove ? path+"?revision="+editingRevision.current : path, remove ? {method: "DELETE"} : {
        method: "PUT", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({intent, level: level === "" ? null : Number(level), until_ms: end,expected_revision:editingRevision.current}),
      });
      if(res.status===409){
        setError("监控已变化。请关闭并重新打开核对。");
        return;
      }
      if (!res.ok) throw Error();
      const saved: Snapshot = await res.json();
      version.current++;
      setData(saved);
      setError("");
      dialog.current?.close();
    } catch {
      setError("保存失败，请重试");
    } finally { setBusy(false); }
  }
  return <>
    <button type="button" className={data?.watch ? "watch-on" : ""} disabled={!data}
      title={data ? ui("设置重点监控") : ui(error || "正在读取监控设置")} onClick={open}>
      <BellRing size={14} /> {data?.watch ? ui("监控中 · ") + ui(labels[data.watch.intent]) : ui("重点监控")}
    </button>
    <dialog ref={dialog} className="watch-dialog" aria-label={ui("重点监控设置")}>
      <form onSubmit={e => { e.preventDefault(); void save(false); }}>
        <h2>{symbol} {ui("· 重点监控")}</h2>
        <fieldset disabled={busy}>
          <legend>{ui("关注方向")}</legend>
          <div className="watch-intent">{(Object.keys(labels) as Intent[]).map(k =>
            <label key={k}><input type="radio" name="intent" checked={intent === k}
              onChange={() => setIntent(k)} />{ui(labels[k])}</label>)}</div>
          <label>{ui("关键价（USDT，可选）")}<input type="number" min="0" step="any"
            value={level} onChange={e => setLevel(e.target.value)} placeholder={ui("自动使用近期价格区间")} /></label>
          <label>{ui("结束时间（北京时间，可选）")}<input type="datetime-local"
            value={until} onChange={e => setUntil(e.target.value)} /></label>
        </fieldset>
        <p>{ui("蓄势、启动或反向破位时，提醒发至 Telegram「监控市场异动」。")}</p>
        {data?.latest && <details><summary>{ui("最近一次提醒")}</summary><pre>{ui(data.latest.detail)}</pre></details>}
        {error && <p role="alert">{ui(error)}</p>}
        <footer>
          {data?.watch && <button type="button" disabled={busy} onClick={() => void save(true)}>{ui("结束监控")}</button>}
          <button type="button" disabled={busy} onClick={() => dialog.current?.close()}>{ui("取消")}</button>
          <button className="watch-save" type="submit" disabled={busy || !data || (level !== "" && !(Number(level)>0))}>
            {busy ? ui("正在保存") : data?.watch ? ui("保存修改") : ui("开始监控")}
          </button>
        </footer>
      </form>
    </dialog>
  </>;
}
