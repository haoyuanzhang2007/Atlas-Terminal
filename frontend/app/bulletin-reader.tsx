"use client";

import { ui, useLanguage } from "./language";
import { ArrowUpRight, Check, ExternalLink, FileText } from "lucide-react";
import {
  memo,
  useCallback,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from "react";
import { useFeed } from "./data";
import { eventKey } from "./event-timeline";
import { symbols } from "./instruments";
import {eventContracts,postBasis,shortBasis} from "./x-contracts";
import {
  base,
  delta,
  fmt,
  pct,
  priceDigits,
  type EventItem,
  type Market,
} from "./types";
import { beijingDateTime, labelTime, wireDuration } from "./time";
import { arrival, publisher } from "./wire-arrival";
import { TraderNotes } from "./trader-notes";

type Article = {
  title: string;
  body?: string;
  transcripts?: string[];
  quote?: { author?: string; text: string };
  photo_count?: number;
};
export type Bulletin = Article &
  EventItem & { announce_at: number; completed?: number; mentions?: string[] };
type Jump = (symbol: string, time: number) => void;

type Spot = {
  anchor: string;
  offset: number;
  ratio: number;
  absolute: number;
  width: number;
};
export type Places = Map<string, Spot>;
type Props = {
  item: Bulletin;
  jump: Jump;
  large: boolean;
  scroll: RefObject<HTMLDivElement | null>;
  places: RefObject<Places>;
  market: Market | null;
  now: number;
  online: boolean;
};
type Stop = { anchor: string; label: string };

function linked(item: Bulletin) {
  return Array.from(
    new Set([
      ...eventContracts(item),
      ...(!item.ai && !item.x_refs ? item.mentions || [] : []),
      ...(item.source === "X"
        ? []
        : (item.related_instruments || []).map((v) => v.replace(/^binance:/, ""))),
    ]),
  ).filter((s) => symbols.includes(s));
}

function LiveLinks({
  item,
  market,
  now,
  online,
  jump,
  large,
}: Omit<Props, "places" | "scroll">) {
  const contracts = useMemo(() => linked(item), [item]);
  const [byReceipt, setByReceipt] = useState(false);
  if (!contracts.length) return null;
  const clock = arrival(item);
  const compare = clock.lag !== null && clock.lag >= 60_000 && !!item.received;
  const at = compare && byReceipt ? item.received! : item.published;
  const showDay = compare && beijingDateTime(item.published).slice(0, 10) !==
    beijingDateTime(item.received!).slice(0, 10);
  return (
    <>
    {compare && (
      <div className="flash-compare" role="group" aria-label={ui("选择 K 线定位时间")} title={clock.title}>
        <span>{ui("K 线定位")} <small>{ui("北京时间")}</small></span>
        {[false, true].map((receipt) => {
          const t = receipt ? item.received! : item.published;
          return (
            <button
              key={String(receipt)}
              type="button"
              aria-pressed={byReceipt === receipt}
              onClick={() => setByReceipt(receipt)}
            >
              {receipt ? ui("收录时") : ui("发布时")}
              <time dateTime={new Date(t).toISOString()}>
                {showDay ? beijingDateTime(t, true).slice(5) : labelTime(t)}
              </time>
            </button>
          );
        })}
      </div>
    )}
    <div className="flash-links" aria-label={ui("关联永续合约")}>
      <small>
        {item.source === "X" && !item.ai && !item.x_refs ? ui("正文提及") : ui("关联合约")}
        {large && <span>{ui("最新价 · 24h 涨跌")}</span>}
      </small>
      {contracts.map((s) => {
        const i = market?.instruments.find((x) => x.symbol === s);
        const ticker = i?.channels.tickers;
        const last = Number(ticker?.last);
        const live =
          online &&
          market?.mode === "binance" &&
          ticker &&
          Number.isFinite(last) &&
          last > 0 &&
          [ticker.ts, ticker.received].every(
            (t) => Number.isFinite(t) && now - t >= -1000 && now - t < 10000,
          );
        const change = live && i ? delta(i) : null;
        const proof = shortBasis(item,s);
        const title = [
          compare ? "定位到" + (byReceipt ? "收录" : "发布") + "时 " + beijingDateTime(at, true) : "",
          postBasis(item,s),
          item.ai?.links?.[s],
          live && ticker
            ? "行情时刻 " + labelTime(ticker.ts) + " 北京时间"
            : "尚无新鲜的实时行情",
        ]
          .filter(Boolean)
          .join(" · ");
        return (
          <button
            key={s}
            type="button"
            title={title}
            aria-label={base(s) + ui(" K 线")}
            onClick={() => jump(s, at)}
          >
            <span>
              {proof && <small>{ui(proof)}</small>}
              {base(s)} {ui("K 线")} <ArrowUpRight size={13} />
            </span>
            {live ? (
              <span className="flash-price">
                {fmt(last, priceDigits(i))}
                {change !== null && Number.isFinite(change) && (
                  <span
                    className={change > 0 ? "pos" : change < 0 ? "neg" : ""}
                  >
                    {!large && "24h "}
                    {pct(change)}
                  </span>
                )}
              </span>
            ) : (
              <span className="flash-price pending">
                {online ? ui("行情待更新") : ui("行情已断开")}
              </span>
            )}
          </button>
        );
      })}
    </div>
    </>
  );
}

function sections(item: Bulletin, article: Article) {
  const same = item.ai?.summary?.trim() === article.title.trim();
  const nav: Stop[] = [];
  const x = item.source === "X";
  if (item.ai?.summary && !same)
    nav.push({ anchor: "summary", label: x ? "AI 整理" : "AI 要点" });
  if (x && item.ai?.observations?.length)
    nav.push({ anchor: "trades", label: "交易记录" });
  nav.push({ anchor: "original", label: x ? "作者原帖" : "消息原文" });
  if (article.quote?.text) nav.push({ anchor: "quote", label: "引用内容" });
  article.transcripts?.forEach((_, index) =>
    nav.push({
      anchor: "photo-" + index,
      label: "图 " + (index + 1) + " 转录",
    }),
  );
  if (!x && item.ai) nav.push({ anchor: "analysis", label: "影响分析" });
  return nav;
}

function restore(body: HTMLElement, spot?: Spot) {
  if (!spot) return;
  const pin = body.querySelector<HTMLElement>(
    '[data-flash-anchor="' + spot.anchor + '"]',
  );
  if (!pin) {
    body.scrollTop = spot.absolute;
    return;
  }
  const offset =
    spot.width === body.clientWidth || spot.offset < 0
      ? spot.offset
      : Math.round(spot.ratio * pin.offsetHeight);
  body.scrollTop = pin.offsetTop + offset;
}

function remember(body: HTMLElement, places: Places, id: string) {
  const position = body.scrollTop;
  if (!body.clientWidth) return;
  if (position < 4) {
    places.delete(id);
    return;
  }
  const stops = Array.from(
    body.querySelectorAll<HTMLElement>("[data-flash-anchor]"),
  );
  const current = stops.filter((n) => n.offsetTop <= position + 20).at(-1);
  const offset = position - (current?.offsetTop || 0);
  places.delete(id);
  places.set(id, {
    anchor: current?.dataset.flashAnchor || "top",
    offset,
    ratio: offset / Math.max(1, current?.offsetHeight || 1),
    absolute: position,
    width: body.clientWidth,
  });
  if (places.size > 60) places.delete(places.keys().next().value!);
}

const Message = memo(function Message({
  item,
  article,
  jump,
  loading,
  error,
}: {
  item: Bulletin;
  article: Article;
  jump: Jump;
  loading: boolean;
  error: string;
}) {
  useLanguage();
  const { title, body, quote, transcripts, photo_count } = article;
  const news = item.source !== "X";
  const summary = item.ai?.summary?.trim();
  const distinct = !!summary && title.trim() !== summary;
  const large = title.length > 160 || title.includes("\n");
  const lag = (item.received || item.published) - item.published;
  const extra = body?.startsWith(title)
    ? body.slice(title.length).trim()
    : body;
  const links = Object.keys(item.ai?.links || {});
  return (
    <article className="flash-story">
      <div className="flash-byline">
        <strong>{publisher(item)}</strong>
        <span>{beijingDateTime(item.published, true).slice(5)} {ui("北京时间")}</span>
        {item.received && lag >= 0 && (
          <span
            data-delayed={lag >= 300000}
            title={
              ui("收录于 ") +
              beijingDateTime(item.received, true) +
              ui(" · 相隔 ") +
              ui(wireDuration(lag))
            }
          >
            {lag >= 300000
              ? ui("约 ") +
                (lag < 3600000
                  ? Math.round(lag / 60000) + " 分钟"
                  : wireDuration(lag)) +
                ui("后收录")
              : ui("发布后 ") + ui(wireDuration(lag)) + ui(" 收录")}
          </span>
        )}
      </div>
      {distinct && (
        <section data-flash-anchor="summary">
          <small className="flash-ai">{news ? ui("AI 要点") : ui("AI 整理")}</small>
          <h2>{summary}</h2>
        </section>
      )}
      {item.ai_pending && (
        <div className="flash-processing">
          {photo_count ? ui("正在识别 ") + photo_count + ui(" 张图片") : ui("原帖已到达")}
          {ui("，分析完成后在此更新")}
        </div>
      )}
      {!news && !!item.ai?.observations?.length && (
        <div data-flash-anchor="trades">
          <TraderNotes event={item} jump={jump} />
        </div>
      )}
      <section data-flash-anchor="original">
        {distinct && <h3>{news ? ui("消息原文") : ui("作者原帖")}</h3>}
        {distinct || large ? (
          <p className="flash-original">{title}</p>
        ) : (
          <h2>{title}</h2>
        )}
        {extra && extra !== title && <p className="flash-original">{ui(extra)}</p>}
      </section>
      {quote?.text && (
        <blockquote data-flash-anchor="quote">
          <strong>{ui("引用")}{quote.author ? " @" + quote.author : ""}</strong>
          <p>{quote.text}</p>
        </blockquote>
      )}
      {transcripts?.map((text, i) => (
        <details
          key={i}
          className="flash-photo"
          data-flash-anchor={"photo-" + i}
          open
        >
          <summary>
            {ui("图片")} {i + 1} {ui("· 文字转录")}{" "}
            <span>{text.trim().split("\n")[0]?.slice(0, 52)}</span>
          </summary>
          <p>{text}</p>
        </details>
      ))}
      {loading && <p role="status">{ui(error || "正在展开完整原文…")}</p>}
      {news && item.ai && (
        <section className="flash-analysis" data-flash-anchor="analysis">
          <h3>{ui("为什么重要")}</h3>
          <p>{item.ai.reason}</p>
          {links.map((link) => {
            const impact = item.ai?.impacts?.[link];
            return (
              <div key={link}>
                <strong data-direction={impact?.direction}>
                  {base(link)} · {ui(impact?.direction || "关联")}
                </strong>
                <span>
                  {impact?.reason || item.ai?.links[link]}
                  {impact?.caveat && (
                    <small className="review-caveat">
                      {ui("待核实")}　{ui(impact.caveat)}
                    </small>
                  )}
                </span>
              </div>
            );
          })}
          {!links.length && <small>{ui("暂无直接关联合约")}</small>}
        </section>
      )}
      {item.url && /^https?:\/\//i.test(item.url) && (
        <a
          className="flash-source"
          target="_blank"
          rel="noreferrer"
          href={item.url}
        >
          {ui("核对来源")} <ExternalLink size={13} />
        </a>
      )}
    </article>
  );
});

export function BulletinReader(props: Props) {
  const { item, jump, scroll, places, large } = props;
  const id = eventKey(item);
  const atOpen = useRef(!!item.ai_pending);
  const [dismissed, setDismissed] = useState(false);
  const query = new URLSearchParams({ source: item.source, event_id: item.id });
  if (item.completed) query.set("edition", String(item.completed));
  const detail = useFeed<Article>(
    item.has_detail ? "events/detail?" + query : null,
    60000,
  );
  // A review update changes the detail URL. Keep the existing full post
  // while retrieving the new edition so the reader never shrinks to the
  // short wire preview. The keyed reader is discarded on a story change.
  const [lastFull, setLastFull] = useState<Article | null>(null);
  useLayoutEffect(() => {
    if (detail.value) setLastFull(detail.value);
  }, [detail.value]);
  const samePost = item.has_detail && lastFull?.title.startsWith(item.title);
  const article = detail.value ?? (samePost ? lastFull : null) ?? item;
  const awaiting = !!item.has_detail && !detail.value;
  const nav = useMemo(() => sections(item, article), [article, item]);
  const ready = atOpen.current && !item.ai_pending && !!item.ai && !dismissed;
  const [reading, setReading] = useState<string>();
  const track = useCallback(
    (box: HTMLElement) => {
      remember(box, places.current, id);
      setReading(places.current.get(id)?.anchor);
    },
    [places, id],
  );
  const skip = useCallback(
    (anchor: string) => {
      const target = scroll.current?.querySelector<HTMLElement>(
        '[data-flash-anchor="' + anchor + '"]',
      );
      if (!scroll.current || !target) return;
      if (target instanceof HTMLDetailsElement) target.open = true;
      scroll.current.scrollTop = Math.max(0, target.offsetTop - 15);
      track(scroll.current);
      scroll.current.focus({ preventScroll: true });
    },
    [scroll, track],
  );
  useLayoutEffect(() => {
    const box = scroll.current;
    if (!box || (awaiting && !samePost)) return;
    const spot = places.current.get(id);
    if (!spot) return;
    if (box.clientWidth) restore(box, spot);
    else {
      const frame = requestAnimationFrame(() => restore(box, spot));
      return () => cancelAnimationFrame(frame);
    }
  }, [scroll, id, article, item, places, large, ready, awaiting, samePost]);
  return (
    <div className="flash-reading">
      <div
        ref={scroll}
        className="flash-body"
        tabIndex={0}
        onScroll={(e) => track(e.currentTarget)}
      >
        <Message
          item={item}
          jump={jump}
          article={article}
          loading={awaiting}
          error={detail.error}
        />
      </div>
      <aside className="flash-side">
        {ready && (
          <div className="flash-arrived" role="status">
            <Check size={14} />
            <span>
              {article.transcripts?.length
                ? ui("图片转录与解读已更新")
                : ui("解读已更新")}
            </span>
            <button
              type="button"
              onClick={() => {
                skip(nav[0].anchor);
                setDismissed(true);
              }}
            >
              {ui("查看")}
            </button>
            <button type="button" onClick={() => setDismissed(true)}>
              {ui("继续阅读")}
            </button>
          </div>
        )}
        {large && nav.length > 1 && (
          <div
            role="navigation"
            className="flash-stops"
            aria-label={ui("快讯内容定位")}
          >
            <strong>
              <FileText size={15} />
              {ui("阅读定位")}
            </strong>
            {nav.map((n) => (
              <button
                type="button"
                key={n.anchor}
                aria-current={reading === n.anchor ? "location" : undefined}
                onClick={() => skip(n.anchor)}
              >
                {ui(n.label)}
              </button>
            ))}
          </div>
        )}
        <LiveLinks key={id} {...props} />
      </aside>
    </div>
  );
}
