"use client";
import { ui } from "./language";
import { useEffect, useState, type FormEvent } from "react";
type Account = { handle: string; daily_budget: number | null };
export default function Accounts() {
  const [rows, setRows] = useState<Account[]>([]),
    [handle, setHandle] = useState(""),
    [error, setError] = useState("");
  async function refresh() {
    const r = await fetch("/api/v1/social/accounts");
    if (!r.ok) throw Error();
    setRows(await r.json());
  }
  useEffect(() => {
    refresh().catch(() => setError("无法读取账号配置"));
  }, []);
  async function change(e: FormEvent | null, name?: string) {
    e?.preventDefault();
    try {
      const r = await fetch(
        "/api/v1/social/accounts" +
          (name ? "/" + encodeURIComponent(name) : ""),
        {
          method: name ? "DELETE" : "PUT",
          headers: { "Content-Type": "application/json" },
          body: name
            ? undefined
            : JSON.stringify({
                handle: handle.replace(/^@/, ""),
                daily_budget: null,
              }),
        },
      );
      if (!r.ok) throw Error();
      await refresh();
      setError("");
      setHandle("");
    } catch {
      setError("配置未保存，请核对账号。");
    }
  }
  return (
    <section className="accounts">
      <h3>{ui("X 观察账号")}</h3>
      <p>{ui("保存关注账号。启用 X 采集服务后接收原创帖和引用帖。")}</p>
      <form onSubmit={(e) => change(e)}>
        <label>
          {ui("账号")}
          <input
            aria-label={ui("X 账号")}
            required
            pattern="@?[A-Za-z0-9_]{1,15}"
            value={handle}
            onChange={(e) => setHandle(e.target.value)}
            placeholder="@username"
          />
        </label>
        <button className="subtle">{ui("保存")}</button>
      </form>
      {error && <p role="alert">{ui(error)}</p>}
      {rows.map((r) => (
        <div className="account-row" key={r.handle}>
          <b>@{r.handle}</b>

          <button onClick={() => change(null, r.handle)}>{ui("移除")}</button>
        </div>
      ))}
    </section>
  );
}
