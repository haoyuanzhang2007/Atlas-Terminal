"use client";

import { englishLabel, ui } from "./language";
import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Search, X } from "lucide-react";
import { useFeed } from "./data";
import { matchesContract } from "./instruments";
import { beijingDateTime } from "./time";
import { agenda, eventKey, orderEvents, when } from "./event-timeline";
import type { EventItem } from "./types";

type Choice = { key: string; name: string; tag: string; symbol?: string; alias?: string; run: () => void };

export default function DeskSearch({
  fixed,
  events,
  open,
  close,
  clock,
}: {
  fixed: Choice[];
  events: EventItem[];
  open: (event: EventItem) => void;
  close: () => void;
  clock: number;
}) {
  const [query, setQuery] = useState("");
  const [deferred, setDeferred] = useState("");
  const [chosen, setChosen] = useState("");
  const [composing, setComposing] = useState(false);
  const modal = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const term = query.toLowerCase().trim();
  useEffect(() => {
    const dialog = modal.current!;
    dialog.showModal();
    input.current?.focus();
    return () => dialog.close();
  }, []);
  useEffect(() => {
    if (composing) return;
    const id = setTimeout(() => setDeferred(term), 280);
    return () => clearTimeout(id);
  }, [term, composing]);
  const full = useFeed<{ items: EventItem[] }>(
    !composing && term === deferred && term.length >= 2
      ? "events?q=" + encodeURIComponent(deferred) + "&demo=true"
      : null,
    60000,
  );
  const matches = (text: string) => text.toLowerCase().includes(term);
  // Keep original titles and user-defined names intact. Index built-in labels
  // in both languages so keyboard shortcuts work after a language change.
  const local = fixed.flatMap((x) => {
    const label = x.key.startsWith("information-") || x.key === "monitoring" || x.tag === "工作区";
    const hit = x.symbol ? matchesContract(x.symbol, term)
      : matches(x.name) || matches(x.alias || "") || (label && matches(englishLabel(x.name)));
    return hit ? [{ ...x, name: label ? ui(x.name) : x.name, tag: ui(x.tag) }] : [];
  });
  const seen = new Set<string>();
  const feed = orderEvents(
    [
      ...events.filter((e) =>
        matches([e.title, e.author, e.ai?.summary, ...(e.entity_labels || [])].join(" ")),
      ),
      ...(full.value?.items || []),
    ],
    clock,
  ).filter((e) => {
    if (seen.has(eventKey(e))) return false;
    seen.add(eventKey(e));
    return true;
  });
  const eventHits = feed.slice(0, 24).map((e) => ({
    key: "event-" + eventKey(e),
    name: e.ai?.summary || e.title,
    tag:
      (agenda(e)
        ? ui("日程")
        : e.source === "X" && e.author
          ? "X · @" + e.author.replace(/^@/, "")
          : e.author || e.source) +
      " · " +
      beijingDateTime(when(e)).slice(5),
    run: () => open(e),
  }));
  const items = term ? [...local.slice(0, 20), ...eventHits, ...local.slice(20, 50)] : local.slice(0, 18);
  const active = Math.max(
    0,
    items.findIndex((x) => x.key === chosen),
  );
  useEffect(() => {
    document.getElementById("search-option-" + active)?.scrollIntoView({ block: "nearest" });
  }, [active, term]);
  const waiting = term.length >= 2 && !full.value && !full.error;
  return (
    <dialog
      ref={modal}
      className="desk-search"
      aria-label={ui("全局搜索")}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="desk-search-inner">
        <div className="search-box">
          <Search size={18} />
          <input
            ref={input}
            role="combobox"
            aria-label={ui("全局搜索")}
            aria-autocomplete="list"
            aria-expanded
            aria-controls="desk-results"
            aria-activedescendant={items.length ? "search-option-" + active : undefined}
            value={query}
            maxLength={80}
            autoComplete="off"
            spellCheck={false}
            placeholder={ui("输入合约、别名、宏观指标、新闻或 X 账号")}
            onCompositionStart={() => setComposing(true)}
            onCompositionEnd={() => setComposing(false)}
            onChange={(e) => {
              setQuery(e.target.value);
              setChosen("");
            }}
            onKeyDown={(e) => {
              if (composing || e.nativeEvent.isComposing || !items.length) return;
              if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                e.preventDefault();
                const dir = e.key === "ArrowUp" ? -1 : 1;
                setChosen(items[(active + dir + items.length) % items.length].key);
              } else if (e.key === "Enter") {
                e.preventDefault();
                items[active].run();
              }
            }}
          />
          <button aria-label={ui("关闭搜索")} onClick={close}>
            <X size={18} />
          </button>
        </div>
        <div className="desk-search-hint" role="status">
          <span>
            {waiting
              ? ui("检索历史事件…")
              : full.error
                ? ui("历史查询失败，显示已载入结果")
                : term
                  ? items.length + ui(" 个匹配项")
                  : ui("工作区与常用合约")}
          </span>
          <span>{ui("↑ ↓ 选择 Enter 打开 Esc 关闭")}</span>
        </div>
        <div id="desk-results" role="listbox" aria-label={ui("搜索结果")}>
          {items.map((x, i) => (
            <button
              role="option"
              type="button"
              aria-selected={i === active}
              tabIndex={-1}
              id={"search-option-" + i}
              className="search-item"
              key={x.key}
              onClick={x.run}
            >
              <b>{x.name}</b>
              <span>{x.tag}</span>
              <ArrowUpRight size={14} />
            </button>
          ))}
          {!items.length && !waiting && (
            <div className="empty">{ui("没有匹配结果，试试合约代码或新闻中的关键词。")}</div>
          )}
        </div>
      </div>
    </dialog>
  );
}
