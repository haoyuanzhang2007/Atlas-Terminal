"use client";

import { ui } from "./language";
import {
  ArrowUpRight,
  BellOff,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  List,
  Maximize2,
  Minimize2,
  Radio,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { useFeed } from "./data";
import { eventKey, weight } from "./event-timeline";
import { BulletinReader, type Bulletin, type Places } from "./bulletin-reader";
import { beijingDateTime } from "./time";
import { refreshReaders } from "./wire-update";
import { publisher } from "./wire-arrival";
import { tradeType } from "./trader-notes";
import { type EventItem, type Market } from "./types";

type Packet = {
  at: number;
  wireTag?: string;
  joined?: number;
  server_at?: number;
  items: Bulletin[];
};
type Props = {
  online: boolean;
  market: Market | null;
  clock: number;
  enabled: boolean;
  openEvent: (item: EventItem) => void;
  trader: (item: EventItem) => void;
  jump: (symbol: string, time: number) => void;
  library: () => void;
};
const QUIET = "atlas.bulletins.quiet";
const SEEN = "atlas.bulletins.read";
const INBOX = "atlas.bulletins.unread";
const LARGE = "atlas.bulletins.fullscreen";
const SIGNAL = "atlas:bulletins";

export function announce(value: Packet) {
  window.dispatchEvent(new CustomEvent(SIGNAL, { detail: value }));
}

function stored(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function save(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* Remain functional in memory only. */
  }
}
function readKeys(storageKey = SEEN): string[] {
  try {
    const value = JSON.parse(stored(storageKey) || "[]");
    return Array.isArray(value)
      ? value.filter((k) => typeof k === "string").slice(0, 160)
      : [];
  } catch {
    return [];
  }
}
function readInBrowser(keys: string[]) {
  const viewed = new Set([...keys, ...readKeys()]);
  save(SEEN, JSON.stringify([...viewed].slice(0, 160)));
  save(INBOX, JSON.stringify(readKeys(INBOX).filter((id) => !viewed.has(id))));
}
function isBusy() {
  const el = document.activeElement;
  return (
    document.hidden ||
    !!document.querySelector(
      "dialog[open], [aria-modal=true], .order-ticket .ot-review",
    ) ||
    !!el?.closest(
      "input,textarea,select,[contenteditable=true],.order-ticket,[role=textbox]",
    )
  );
}
function cardTitle(e: Bulletin) {
  return e.source === "X"
    ? "X 订阅"
    : e.source === "Official"
      ? "重要公告"
      : "高关注快讯";
}

function Inbox({
  items,
  unread,
  readArticle,
  quiet,
  ready,
  error,
}: {
  items: Bulletin[];
  unread: string[];
  readArticle: (item: Bulletin) => void;
  quiet: boolean;
  ready: boolean;
  error: string;
}) {
  const [filter, setFilter] = useState("全部");
  const unreadSet = new Set(unread);
  const visible = items.filter(
    (e) =>
      filter === "全部" ||
      (filter === "未读"
        ? unreadSet.has(eventKey(e))
        : filter === "X 订阅"
          ? e.source === "X"
          : e.source !== "X"),
  );
  return (
    <section className="flash-index">
      <header>
        {["全部", "未读", "重要消息", "X 订阅"].map((name) => (
          <button
            key={name}
            aria-pressed={filter === name}
            onClick={() => setFilter(name)}
          >
            {ui(name)}
            {name === "未读" && unread.length > 0 && ui(" " + unread.length)}
          </button>
        ))}
        <time>{ui("最近一小时 · 北京时间")}</time>
      </header>
      {error && <p role="alert">{ui(error)}</p>}
      {visible.length === 0 && (
        <div className="flash-blank">
          <Radio size={26} />
          <strong>
            {!ready
              ? ui("正在同步最近快讯…")
              : filter === "未读"
                ? ui("未读快讯已清空")
                : filter === "全部"
                  ? ui("最近一小时暂无新快讯")
                  : ui("这一类暂时没有快讯")}
          </strong>
          <p>
            {quiet
              ? ui("静默已开启，新消息保留在快讯列表中。")
              : ui("收到订阅的 X 动态或重要度达到 4 分的消息时，Atlas 会自动展开。")}
          </p>
        </div>
      )}
      {visible.map((item) => {
        const id = eventKey(item);
        const isNew = unreadSet.has(id);
        const source = item.author
          ? item.source === "X"
            ? "@" + item.author.replace(/^@/, "")
            : item.author
          : cardTitle(item);
        return (
          <button
            type="button"
            key={id}
            className="flash-row"
            data-unread={isNew}
            onClick={() => readArticle(item)}
          >
            <time>{beijingDateTime(item.announce_at, true).slice(11)}</time>
            <div>
              <small>
                <b>{source}</b>
                <span>
                  {item.source === "X"
                    ? ui(tradeType(item) || (item.ai_pending ? "分析中" : "X 订阅"))
                    : ui("重要度 ") + weight(item) + "/5"}
                </span>
                {isNew && <em>{ui("未读")}</em>}
              </small>
              <strong>
                {item.ai?.summary || item.title || ui("查看完整原帖")}
              </strong>
            </div>
            <ChevronRight size={17} />
          </button>
        );
      })}
    </section>
  );
}

export function BulletinDesk({
  online,
  market,
  clock,
  enabled,
  openEvent,
  trader,
  jump,
  library,
}: Props) {
  const [quiet, setQuiet] = useState(false);
  const [items, setItems] = useState<Bulletin[]>([]);
  const [unread, setUnread] = useState<string[]>([]);
  const [reading, setReading] = useState<Bulletin | null>(null);
  const [large, setLarge] = useState(false);
  const [inbox, setInbox] = useState(false);
  const [pending, setPending] = useState<string[]>([]);
  const quietRef = useRef(false);
  const baseline = useRef(0);
  const edition = useRef(0);
  const known = useRef(new Set<string>());
  const dialog = useRef<HTMLDialogElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const places = useRef<Places>(new Map());
  const onChart = useRef(jump);
  useLayoutEffect(() => {
    onChart.current = jump;
  }, [jump]);
  const lastPointer = useRef(0);
  const held = useRef(false);
  const key = reading ? eventKey(reading) : "";
  const current = items.find((e) => eventKey(e) === key) || reading;
  const index = items.findIndex((e) => eventKey(e) === key);
  const opened = !!current || inbox;

  const show = useCallback((item: Bulletin) => {
    const id = eventKey(item);
    readInBrowser([id]);
    setUnread((keys) => keys.filter((k) => k !== id));
    setPending((keys) => keys.filter((k) => k !== id));
    setReading(item);
    setInbox(false);
  }, []);
  const hide = useCallback(() => {
    setPending([]);
    setReading(null);
    setInbox(false);
  }, []);
  function mute(value: boolean) {
    quietRef.current = value;
    save(QUIET, value ? "1" : "0");
    setQuiet(value);
    setPending([]);
    if (value) hide();
  }
  const receive = useCallback((packet: Packet) => {
    if (
      !Array.isArray(packet?.items) ||
      !Number.isFinite(packet.at) ||
      packet.at <= edition.current
    )
      return;
    const initial = edition.current === 0;
    if (initial)
      baseline.current = packet.joined || packet.server_at || packet.at;
    edition.current = packet.at;
    const read = new Set(readKeys());
    const valid = packet.items.filter(
      (e) => e.source === "X" || weight(e) >= 4,
    );
    const fresh = valid
      .filter((e) => {
        const id = eventKey(e);
        return (
          !known.current.has(id) &&
          !read.has(id) &&
          e.announce_at >= baseline.current
        );
      })
      .reverse();
    const next = new Set(valid.map(eventKey));
    known.current = next;
    setItems(valid);
    const prior = readKeys(INBOX);
    const saved = [...new Set([...prior, ...fresh.map(eventKey)])].filter(
      (k) => next.has(k) && !read.has(k),
    );
    if (fresh.length || prior.some((k) => read.has(k)))
      save(INBOX, JSON.stringify(saved.slice(-60)));
    setReading((prev) =>
      prev ? valid.find((e) => eventKey(e) === eventKey(prev)) || prev : null,
    );
    setUnread((keys) =>
      [...new Set([...prior, ...keys, ...fresh.map(eventKey)])].filter(
        (k) => next.has(k) && !read.has(k),
      ),
    );
    setPending((keys) =>
      quietRef.current
        ? []
        : [...new Set([...keys, ...fresh.map(eventKey)])].filter(
            (k) => next.has(k) && !read.has(k),
          ),
    );
    if (!initial || fresh.length) refreshReaders(packet.wireTag);
  }, []);

  useEffect(() => {
    quietRef.current = stored(QUIET) === "1";
    setQuiet(quietRef.current);
    setLarge(stored(LARGE) === "1");
    function ingest(e: Event) {
      receive((e as CustomEvent<Packet>).detail);
    }
    function sync(e: StorageEvent) {
      if (e.key === LARGE) setLarge(e.newValue === "1");
      if (e.key === QUIET) {
        const value = e.newValue === "1";
        quietRef.current = value;
        setQuiet(value);
        setPending([]);
        if (value) hide();
      }
      if (e.key === SEEN) {
        const read = new Set(readKeys());
        setUnread((keys) => keys.filter((k) => !read.has(k)));
        setPending((keys) => keys.filter((k) => !read.has(k)));
      }
    }
    function down() {
      held.current = true;
    }
    function up() {
      held.current = false;
      lastPointer.current = performance.now();
    }
    window.addEventListener(SIGNAL, ingest);
    window.addEventListener("storage", sync);
    window.addEventListener("pointerdown", down, true);
    window.addEventListener("pointerup", up, true);
    window.addEventListener("pointercancel", up, true);
    window.addEventListener("blur", up);
    return () => {
      window.removeEventListener(SIGNAL, ingest);
      window.removeEventListener("storage", sync);
      window.removeEventListener("pointerdown", down, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", up, true);
      window.removeEventListener("blur", up);
    };
  }, [receive, hide]);
  // Normally no polling. The same public snapshot bridges a dropped socket.
  const fallback = useFeed<Packet>(
    !online && enabled ? "intelligence/bulletins" : null,
    3500,
    true,
  );
  useEffect(() => {
    if (fallback.value) receive(fallback.value);
  }, [fallback.value, receive]);

  useEffect(() => {
    if (quiet || opened || !pending.length) return;
    let timer: ReturnType<typeof setTimeout>;
    let cancelled = false;
    function claim() {
      if (cancelled || quietRef.current || stored(QUIET) === "1") return;
      if (
        isBusy() ||
        held.current ||
        performance.now() - lastPointer.current < 420
      ) {
        timer = setTimeout(openWhenSafe, 380);
        return;
      }
      const viewed = readKeys();
      const item = items.find(
        (e) => pending.includes(eventKey(e)) && !viewed.includes(eventKey(e)),
      );
      if (item) show(item);
      else setPending([]);
    }
    function openWhenSafe() {
      if (cancelled) return;
      // Two visible windows can receive the same packet before storage events arrive.
      // Serialize only the read-and-mark operation. Never hold the lock while reading.
      if (navigator.locks)
        void navigator.locks.request("atlas-bulletin", claim).catch(claim);
      else claim();
    }
    openWhenSafe();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [pending, quiet, items, opened, show]);
  useEffect(() => {
    const d = dialog.current;
    if (!d || !opened) return;
    if (!d.open) d.showModal();
    return () => {
      if (d.open) d.close();
    };
  }, [opened]);
  useEffect(() => {
    if (inbox) scroll.current?.scrollTo(0, 0);
    scroll.current?.focus({ preventScroll: true });
  }, [key, inbox]);
  function markAll() {
    readInBrowser(items.map(eventKey));
    setUnread([]);
    setPending([]);
  }
  function resize() {
    save(LARGE, large ? "0" : "1");
    setLarge(!large);
  }
  function readLatest() {
    const item = items.find((e) => unread.includes(eventKey(e)));
    if (item) show(item);
    else setInbox(true);
  }
  function visit(item: Bulletin) {
    hide();
    openEvent(item);
  }
  const chart = useCallback(
    (symbol: string, at: number) => {
      hide();
      onChart.current(symbol, at);
    },
    [hide],
  );
  const waiting = items.find((item) => pending.includes(eventKey(item)));
  const incoming = !inbox && !quiet && waiting;

  return (
    <>
      <div className="flash-switch" data-quiet={quiet}>
        <button
          aria-label={ui("全站快讯")}
          type="button"
          onClick={readLatest}
          title={
            items.length
              ? ui("最近一小时的高关注信息和 X 动态")
              : ui("最近一小时暂无高关注信息和 X 动态")
          }
          aria-haspopup="dialog"
        >
          <Radio size={15} />
          {ui("快讯")}{unread.length > 0 && <b>{unread.length}</b>}
        </button>
        <button
          aria-label={ui("静默模式")}
          aria-pressed={quiet}
          type="button"
          onClick={() => mute(!quiet)}
          title={quiet ? ui("静默中，点击恢复弹窗") : ui("开启静默，继续收集未读快讯")}
        >
          <BellOff size={15} />
          {quiet && ui("静默")}
        </button>
      </div>
      {waiting && !opened && !quiet && (
        <div className="flash-wait" role="status">
          <Radio size={16} />
          <b>{ui(cardTitle(waiting))}</b>
          <span>{waiting.ai?.summary || waiting.title}</span>
          <button onClick={readLatest}>{ui("阅读")}</button>
        </div>
      )}
      {opened && (
        <dialog
          className="flash-panel"
          ref={dialog}
          data-large={large}
          data-kind={inbox ? "index" : current?.source}
          data-list={inbox}
          aria-label={ui("全站快讯阅读")}
          onCancel={(e) => {
            e.preventDefault();
            hide();
          }}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (
              inbox ||
              e.altKey ||
              e.ctrlKey ||
              e.metaKey ||
              e.shiftKey ||
              index < 0
            )
              return;
            const next =
              e.key === "ArrowLeft"
                ? index - 1
                : e.key === "ArrowRight"
                  ? index + 1
                  : -1;
            if (items[next]) {
              e.preventDefault();
              show(items[next]);
            }
          }}
          onPointerDown={(e) => e.stopPropagation()}
        >
          <div className="flash-heading">
            <strong>
              <Radio size={18} />
              {inbox || !current ? ui("快讯列表") : ui(cardTitle(current))}
            </strong>
            {!inbox && !incoming && current && (
              <span>
                {ui(tradeType(current) ||
                  current.ai?.news_kind ||
                  current.topic_label ||
                  "")}
              </span>
            )}
            {!inbox && current && current.source !== "X" && (
              <b>{ui("重要度")} {weight(current)}/5</b>
            )}
            {incoming ? (
              <div className="flash-new" aria-live="polite" aria-atomic="true">
                <button
                  type="button"
                  key={eventKey(incoming)}
                  onClick={() => show(incoming)}
                  title={
                    ui(publisher(incoming) +
                    " · " +
                    (incoming.ai?.summary || incoming.title).slice(0, 200))
                  }
                >
                  <b>{ui("新到")} {pending.length} {ui("条")}</b>
                  <span>
                    {publisher(incoming)}　
                    {incoming.ai?.summary || incoming.title}
                  </span>
                  <ChevronRight size={14} />
                </button>
              </div>
            ) : (
              <i />
            )}
            {!inbox && (
              <button onClick={() => setInbox(true)}>
                <List size={15} />
                {ui("快讯列表")}
              </button>
            )}
            <button
              onClick={() => mute(!quiet)}
              title={ui("静默时仅保留未读，不影响 Telegram")}
            >
              <BellOff size={15} />
              {quiet ? ui("恢复弹窗") : ui("静默")}
            </button>
            <button
              aria-label={large ? ui("恢复半屏") : ui("全屏阅读")}
              title={large ? ui("恢复半屏") : ui("全屏阅读")}
              onClick={resize}
            >
              {large ? <Minimize2 size={17} /> : <Maximize2 size={17} />}
            </button>
            <button aria-label={ui("关闭快讯")} title={ui("关闭 · Esc")} onClick={hide}>
              <X size={19} />
            </button>
          </div>
          {inbox ? (
            <>
              <div className="flash-body" ref={scroll} tabIndex={0}>
                <Inbox
                  items={items}
                  unread={unread}
                  readArticle={show}
                  quiet={quiet}
                  error={online ? "" : fallback.error}
                  ready={!!edition.current || !enabled}
                />
              </div>
              <div className="flash-footer">
                <button disabled={!unread.length} onClick={markAll}>
                  <CheckCheck size={16} />
                  {ui("全部标为已读")}
                </button>
                <i />
                <button
                  className="flash-open"
                  onClick={() => {
                    hide();
                    library();
                  }}
                >
                  {ui("查看全部历史")} <ArrowUpRight size={15} />
                </button>
                {current ? (
                  <button
                    className="flash-primary"
                    onClick={() => setInbox(false)}
                  >
                    {ui("继续阅读")}
                  </button>
                ) : (
                  <button className="flash-primary" onClick={hide}>
                    {ui("关闭列表")}
                  </button>
                )}
              </div>
            </>
          ) : (
            current && (
              <>
                <BulletinReader
                  key={key}
                  item={current}
                  jump={chart}
                  large={large}
                  scroll={scroll}
                  places={places}
                  now={clock}
                  market={market}
                  online={online}
                />
                <div className="flash-footer">
                  <button
                    aria-label={ui("上一条快讯")}
                    title={ui("上一条 · ←")}
                    disabled={index < 1}
                    onClick={() => show(items[index - 1])}
                  >
                    <ChevronLeft size={17} />
                  </button>
                  <span>
                    {index < 0 ? ui("当前") : ui(index + 1 + " / " + items.length)}
                  </span>
                  <button
                    aria-label={ui("下一条快讯")}
                    title={ui("下一条 · →")}
                    disabled={index < 0 || index >= items.length - 1}
                    onClick={() => show(items[index + 1])}
                  >
                    <ChevronRight size={17} />
                  </button>
                  <i />
                  {current.source === "X" && (
                    <button
                      type="button"
                      onClick={() => {
                        hide();
                        trader(current);
                      }}
                    >
                      {ui("交易员时间线")}
                    </button>
                  )}
                  <button className="flash-open" onClick={() => visit(current)}>
                    {ui("在信息中心打开")} <ArrowUpRight size={15} />
                  </button>
                  {unread.length ? (
                    <button className="flash-primary" onClick={readLatest}>
                      {ui("下一条未读 ·")} {unread.length}
                    </button>
                  ) : (
                    <button className="flash-primary" onClick={hide}>
                      {ui("读完了")}
                    </button>
                  )}
                </div>
              </>
            )
          )}
        </dialog>
      )}
    </>
  );
}
