"use client";
import { ui } from "./language";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { Bookmark, Check, Link2, NotebookPen, Plus, RefreshCw, X } from "lucide-react";
import { eventKey } from "./event-timeline";
import { symbols } from "./instruments";
import { beijingDateTime } from "./time";
import { base, type EventItem } from "./types";

export type Profile = {
  revision: number;
  checkpoint: number;
  terms: string[];
  authors: string[];
  symbols: string[];
};
type Mark = { revision: number; saved: boolean; note: string; updated?: number };
const sign = "atlas-reader-v1";

export function address(path: string, demo = false) {
  return "/api/v1/intelligence/" + path + (demo ? (path.includes("?") ? "&" : "?") + "demo=true" : "");
}
export async function read<T>(path: string, demo: boolean, signal?: AbortSignal, data?: unknown): Promise<T> {
  const response = await fetch(address(path, demo), {
    cache: "no-store",
    signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(12000)]) : AbortSignal.timeout(12000),
    ...(data
      ? { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }
      : {}),
  });
  if (!response.ok) {
    const reason = await response.json().catch(() => null);
    const error = new Error(
      typeof reason?.detail === "string"
        ? reason.detail
        : response.status === 422
          ? "请检查时间和筛选条件"
          : "暂时无法读取，请稍后重试",
    );
    error.name = response.status === 409 ? "Conflict" : "RequestFailure";
    throw error;
  }
  return response.json();
}
export function explain(reason: unknown) {
  return reason instanceof Error && ["Conflict", "RequestFailure", "Validation"].includes(reason.name)
    ? reason.message
    : "连接未完成，请重试";
}

type Reader = {
  demo: boolean;
  profile: Profile | null;
  error: string;
  busy: boolean;
  reload: () => void;
  save: (p: Profile) => Promise<void>;
  showEditor: () => void;
  changed: number;
  updated: () => void;
  drafts: Map<string, { text: string; revision: number }>;
};
const Context = createContext<Reader | null>(null);
export const useReader = () => useContext(Context)!;

export function ReaderProvider({
  demo,
  events,
  children,
}: {
  demo: boolean;
  events: EventItem[];
  children: ReactNode;
}) {
  const [profile, setProfile] = useState<Profile | null>(null),
    [error, setError] = useState(""),
    [open, setOpen] = useState(false);
  const [changed, setChanged] = useState(0),
    [cycle, setCycle] = useState(0),
    [busy, setBusy] = useState(false);
  const drafts = useRef(new Map<string, { text: string; revision: number }>());
  const bus = useRef<BroadcastChannel | null>(null);
  const reload = useCallback(() => setCycle((n) => n + 1), []);
  const updated = useCallback(() => {
    setChanged((n) => n + 1);
    bus.current?.postMessage("mark");
  }, []);
  useEffect(() => {
    if (!("BroadcastChannel" in window)) return;
    const channel = new BroadcastChannel(sign);
    bus.current = channel;
    channel.onmessage = (ev) => {
      if (ev.data === "profile") reload();
      if (ev.data === "mark") setChanged((n) => n + 1);
    };
    return () => {
      channel.close();
      bus.current = null;
    };
  }, [reload]);
  useEffect(() => {
    const c = new AbortController();
    read<Profile>("profile", demo, c.signal)
      .then((p) => {
        if (!c.signal.aborted) {
          setProfile((current) => (current && current.revision > p.revision ? current : p));
          setError("");
        }
      })
      .catch((err) => {
        if (!c.signal.aborted) setError(explain(err));
      });
    return () => c.abort();
  }, [demo, cycle]);
  async function save(p: Profile) {
    setBusy(true);
    try {
      const result = await read<Profile>("profile", demo, undefined, p);
      setProfile(result);
      setError("");
      bus.current?.postMessage("profile");
    } catch (e) {
      if (e instanceof Error && e.name === "Conflict") reload();
      throw e;
    } finally {
      setBusy(false);
    }
  }
  return (
    <Context.Provider
      value={{
        demo,
        profile,
        error,
        busy,
        reload,
        save,
        showEditor: () => setOpen(true),
        updated,
        changed,
        drafts: drafts.current,
      }}
    >
      {children}
      {open && profile && <ProfileDialog original={profile} events={events} close={() => setOpen(false)} />}
    </Context.Provider>
  );
}

function ProfileDialog({
  original,
  events,
  close,
}: {
  original: Profile;
  events: EventItem[];
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState(original);
  const [term, setTerm] = useState(""),
    [author, setAuthor] = useState(""),
    [message, setMessage] = useState("");
  const { busy, save } = useReader();
  const stale = draft.revision !== original.revision;
  const authors = [
    ...new Set(events.flatMap((e) => (e.author && e.source !== "Calendar" ? [e.author] : []))),
  ];
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);
  function add(key: "terms" | "authors", raw: string) {
    const values = raw
      .split(/[，,、\n]/)
      .map((x) => (key === "terms" ? x.trim() : x.trim().replace(/^@/, "")))
      .filter(Boolean);
    if (values.some((x) => x.length > 64 || x.length < (key === "terms" ? 2 : 1))) {
      setMessage("每个关键词 2 至 64 字，来源最多 64 字。");
      return;
    }
    const all = new Map([...draft[key], ...values].map((x) => [x.toLowerCase(), x]));
    if (all.size > (key === "terms" ? 12 : 24)) {
      setMessage("最多设置 12 个关键词、24 个来源。");
      return;
    }
    setDraft({ ...draft, [key]: [...all.values()] });
    (key === "terms" ? setTerm : setAuthor)("");
    setMessage("");
  }
  function toggle(key: "terms" | "authors" | "symbols", v: string) {
    const current = draft[key];
    if (key === "authors" && current.length >= 24 && !current.includes(v)) {
      setMessage("最多设置 24 个来源。");
      return;
    }
    setDraft({ ...draft, [key]: current.includes(v) ? current.filter((x) => x !== v) : [...current, v] });
    setMessage("");
  }
  async function submit() {
    if (term.trim() || author.trim()) {
      setMessage("还有输入未添加，请按回车加入关注条件。");
      return;
    }
    try {
      await save(draft);
      close();
    } catch (e) {
      setMessage(explain(e));
    }
  }
  return (
    <dialog
      className="reader-dialog"
      aria-labelledby="reader-title"
      ref={dialog}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <header>
        <h2 id="reader-title">{ui("编辑我的关注")}</h2>
        <button disabled={busy} aria-label={ui("关闭关注设置")} onClick={close}>
          <X size={19} />
        </button>
      </header>
      <p>{ui("符合任意一项就会收录到「我的关注」。仅在终端筛选，不会变更 X 订阅或消息推送。")}</p>
      <section>
        <h3>{ui("关注合约")}</h3>
        <div className="reader-tags">
          {symbols.map((s) => (
            <button key={s} aria-pressed={draft.symbols.includes(s)} onClick={() => toggle("symbols", s)}>
              {base(s)}
            </button>
          ))}
        </div>
      </section>
      {(["terms", "authors"] as const).map((key) => {
        const words = key === "terms",
          label = words ? "关键词" : "来源与账号";
        return (
          <section key={key}>
            <h3>
              {ui(label)}
              <small>
                {draft[key].length} / {words ? 12 : 24}
              </small>
            </h3>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                add(key, words ? term : author);
              }}
            >
              <input
                aria-label={ui("添加") + ui(label)}
                value={words ? term : author}
                placeholder={words ? ui("输入关键词，用逗号隔开，也匹配图片文字") : ui("作者、机构或 X 账号")}
                onChange={(e) => (words ? setTerm : setAuthor)(e.target.value)}
              />
              <button type="submit">
                <Plus size={14} />
                {ui("添加")}
              </button>
            </form>
            <div className="reader-tags">
              {draft[key].map((t) => (
                <button key={t} aria-label={ui("取消关注 ") + ui(t)} aria-pressed onClick={() => toggle(key, t)}>
                  {ui(t)}
                  <X size={12} />
                </button>
              ))}
              {!words &&
                authors
                  .filter((a) => !draft.authors.includes(a))
                  .map((a) => (
                    <button key={a} aria-pressed={false} onClick={() => toggle(key, a)}>
                      {ui(a)}
                    </button>
                  ))}
            </div>
          </section>
        );
      })}
      {stale && (
        <div className="reader-conflict" role="alert">
          {ui("另一窗口已更新关注与阅读进度。")}
          <button
            onClick={() => {
              setDraft(original);
              setMessage("");
            }}
          >
            {ui("载入最新设置")}
          </button>
        </div>
      )}
      {message && <p role="alert">{ui(message)}</p>}
      <footer>
        <button onClick={close} disabled={busy}>
          {ui("取消")}
        </button>
        <button className="reader-primary" onClick={submit} disabled={stale || busy}>
          {busy ? ui("保存中…") : ui("保存关注")}
        </button>
      </footer>
    </dialog>
  );
}

export function BookmarkTools({ event }: { event: EventItem }) {
  const { demo, updated, changed, drafts } = useReader();
  const key = eventKey(event);
  const [entry, setEntry] = useState<Mark | null>(null);
  const [draft, setDraft] = useState(() => drafts.get(key));
  const [expanded, setExpanded] = useState(!!draft),
    [busy, setBusy] = useState(false),
    [feedback, setFeedback] = useState("");
  const [conflict, setConflict] = useState(false),
    [cycle, setCycle] = useState(0);
  const [copied, setCopied] = useState(false),
    [unavailable, setUnavailable] = useState(false);
  const target = new URLSearchParams({ source: event.source, event_id: event.id }).toString();
  const stale = !!draft && !!entry && draft.revision !== entry.revision;
  const note = draft?.text ?? entry?.note ?? "";
  useEffect(() => {
    const job = new AbortController();
    const delay = setTimeout(() => {
      read<Mark>("mark?" + target, demo, job.signal)
        .then((r) => {
          if (!job.signal.aborted) {
            setEntry((current) => (current && current.revision > r.revision ? current : r));
            setUnavailable(false);
          }
        })
        .catch(() => {
          if (!job.signal.aborted) setUnavailable(true);
        });
    }, 120);
    return () => {
      job.abort();
      clearTimeout(delay);
    };
  }, [target, cycle, demo, changed]);
  function edit(text: string) {
    const next = { text, revision: draft?.revision ?? entry?.revision ?? 0 };
    if (text === entry?.note) {
      drafts.delete(key);
      setDraft(undefined);
    } else {
      drafts.set(key, next);
      setDraft(next);
    }
    setFeedback("");
  }
  async function commit(saved: boolean) {
    if (!entry || busy || stale || conflict) return;
    if (!saved && (note || entry.note)) {
      setExpanded(true);
      if (!window.confirm(ui("移除收藏也会删除笔记，确定继续吗？"))) return;
    }
    setBusy(true);
    setFeedback("");
    try {
      const result = await read<Mark>("mark", demo, undefined, {
        source: event.source,
        event_id: event.id,
        revision: entry.revision,
        saved,
        note: saved ? note : "",
      });
      setEntry(result);
      setDraft(undefined);
      drafts.delete(key);
      updated();
      setFeedback(saved ? "已保存" : "已移除");
      setExpanded(false);
    } catch (e) {
      if (e instanceof Error && e.name === "Conflict") {
        setConflict(true);
        setCycle((n) => n + 1);
      }
      setFeedback(explain(e));
      setExpanded(true);
    } finally {
      setBusy(false);
    }
  }
  async function copy() {
    const u = new URL("/events/", location.origin);
    u.searchParams.set("story", key);
    try {
      await navigator.clipboard.writeText(u.href);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setExpanded(true);
      setFeedback("浏览器未允许复制，可复制此链接 " + u.href);
    }
  }
  const disabled = !entry || busy || unavailable || conflict || stale;
  return (
    <div className="reader-bookmark">
      <div>
        {unavailable ? (
          <button aria-label={ui("重试读取收藏")} onClick={() => setCycle((n) => n + 1)}>
            <RefreshCw size={13} />
            {ui("收藏重试")}
          </button>
        ) : (
          <button
            aria-label={entry?.saved ? ui("移除收藏") : ui("收藏事件")}
            aria-pressed={!!entry?.saved}
            disabled={disabled}
            onClick={() => commit(!entry?.saved)}
          >
            <Bookmark size={14} fill={entry?.saved ? "currentColor" : "none"} />
            {entry?.saved ? ui("已收藏") : ui("收藏")}
          </button>
        )}
        <button aria-expanded={expanded} disabled={!entry} onClick={() => setExpanded(!expanded)}>
          <NotebookPen size={14} />
          {draft ? ui("笔记草稿") : entry?.note ? ui("查看笔记") : ui("写笔记")}
        </button>
        <button onClick={copy} aria-label={ui("复制终端事件链接")}>
          {copied ? <Check size={14} /> : <Link2 size={14} />}
          {copied ? ui("已复制") : ui("复制链接")}
        </button>
        {event.url && (
          <a href={event.url} target="_blank" rel="noreferrer">
            {ui("原文 ↗")}
          </a>
        )}
      </div>
      {expanded && (
        <section>
          <textarea
            aria-label={ui("事件笔记")}
            placeholder={ui("补充判断、待确认的线索或复盘要点…")}
            value={note}
            maxLength={1200}
            disabled={busy || stale || conflict}
            onChange={(e) => edit(e.target.value)}
          />
          {(conflict || stale) && (
            <div className="reader-conflict" role="alert">
              {ui("另一个窗口已修改。最新笔记")}
              <br />
              {entry?.note || ui("（空）")}
              <div>
                <button
                  onClick={() => {
                    setDraft(undefined);
                    drafts.delete(key);
                    setConflict(false);
                    setFeedback("");
                  }}
                >
                  {ui("采用最新记录")}
                </button>
                <button
                  onClick={() => {
                    const data = { text: note, revision: entry?.revision ?? 0 };
                    drafts.set(key, data);
                    setDraft(data);
                    setConflict(false);
                    setFeedback("");
                  }}
                >
                  {ui("保留草稿继续编辑")}
                </button>
              </div>
            </div>
          )}
          <div>
            <small>
              {draft
                ? ui("未保存 · 留在当前信息中心")
                : entry?.updated
                  ? ui("更新于 ") + beijingDateTime(entry.updated)
                  : ui("笔记仅保存在个人终端")}{" "}
              · {note.length}/1200
            </small>
            <button className="reader-primary" disabled={disabled} onClick={() => commit(true)}>
              {busy ? ui("保存中…") : entry?.saved ? ui("保存笔记") : ui("收藏并保存")}
            </button>
          </div>
          {feedback && <p role="status">{ui(feedback)}</p>}
        </section>
      )}
    </div>
  );
}
