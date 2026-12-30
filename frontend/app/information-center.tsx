"use client";
import { ui, useLanguage } from "./language";
import { useEffect, useState, type ComponentProps } from "react";
import {
  Bookmark,
  Activity,
  BookOpenText,
  Focus,
  History,
  Newspaper,
  Radio,
  Search,
  Timer,
  UsersRound,
} from "lucide-react";
import EventDesk from "./event-desk";
import MarketMoves from "./market-moves";
import { eventKey } from "./event-timeline";
import { channelFilter } from "./arrival-filter";
import { ReaderProvider, read, explain } from "./reader-tools";
import NewsLibrary, { type LibrarySeed } from "./news-library";
import SessionBrief from "./session-brief";
import DigestRoom from "./digest-room";
import WireTiming from "./wire-timing";
import NewsWatch from "./news-watch";
import TraderRoom from "./trader-room";
import { beijingDateTime } from "./time";
import { type EventItem } from "./types";

const tabs = [
  ["live", "实时快讯", Radio],
  ["moves", "市场异动", Activity],
  ["news", "重点新闻", Newspaper],
  ["traders", "交易员动态", UsersRound],
  ["brief", "离开回顾", History],
  ["digests", "盘前简报", BookOpenText],
  ["all", "全库检索", Search],
  ["following", "我的关注", Focus],
  ["saved", "收藏夹", Bookmark],
  ["timing", "来源时效", Timer],
] as const;
type Tab = (typeof tabs)[number][0];
type Props = ComponentProps<typeof EventDesk> & {
  demo: boolean;
  setDemo: (checked: boolean) => void;
};

function initial() {
  const query = new URLSearchParams(
    typeof location === "undefined" ? "" : location.search,
  );
  return {
    tab: tabs.find((t) => t[0] === query.get("view"))?.[0] || ("live" as Tab),
    key: query.get("story") || "",
  };
}
export default function InformationCenter({ demo, setDemo, ...desk }: Props) {
  useLanguage();
  const [target, setTarget] = useState(initial);
  const [seed, setSeed] = useState<LibrarySeed>({});
  const [located, setLocated] = useState<EventItem | null>(null);
  const [error, setError] = useState("");
  const tab = target.tab;
  const pin = target.key;
  const fixture = desk.status?.mode === "fixture";
  const sample = fixture && demo;
  const already = !!pin && desk.events.some((e) => eventKey(e) === pin);
  useEffect(() => {
    if (!pin || already || tab !== "live") return;
    const c = new AbortController();
    const cut = pin.indexOf("/");
    const params = new URLSearchParams({
      source: pin.slice(0, cut),
      event_id: pin.slice(cut + 1),
    });
    read<EventItem>("story?" + params, sample, c.signal)
      .then((item) => {
        if (!c.signal.aborted) {
          setLocated(item);
          setError("");
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(explain(e));
      });
    return () => c.abort();
  }, [pin, sample, already, tab]);
  function navigate(next: Tab, q: LibrarySeed = {}) {
    const url = new URL("/events/", location.origin);
    if (next !== "live") url.searchParams.set("view", next);
    if(next==="timing" && seed.timing) {
      url.searchParams.set("feed",seed.timing.feed);
      url.searchParams.set("hours",String(seed.timing.hours));
    }
    if(next==="news" && seed.newsWatch) {
      url.searchParams.set("group",seed.newsWatch.group);
      url.searchParams.set("hours",String(seed.newsWatch.hours));
    }
    window.history.replaceState(null, "", url);
    setSeed(q);
    setTarget({ tab: next, key: "" });
    setError("");
    setLocated(null);
    if (next === "live") desk.setSource("全部");
  }
  function showStory(key: string) {
    const url = new URL("/events/", location.origin);
    url.searchParams.set("story", key);
    window.history.replaceState(null, "", url);
    setError("");
    setLocated(null);
    desk.setSource("全部");
    setTarget({ tab: "live", key });
  }
  function showTrader(item:EventItem) {
    const url=new URL("/events/",location.origin);
    url.searchParams.set("view","traders");
    url.searchParams.set("post",item.id);
    if(Date.now()-item.published>7*86400000)url.searchParams.set("hours","720");
    window.history.replaceState(null,"",url);
    setTarget({tab:"traders",key:""});
    setLocated(null);
    setError("");
  }
  const resolved =
    pin && located && eventKey(located) === pin && !already
      ? [located, ...desk.events]
      : desk.events;
  const id =
    pin && (already || (located && eventKey(located) === pin))
      ? pin
      : desk.initialSelection;
  const p = { clock: desk.clock, symbol: desk.symbol, jump: desk.jump };
  return (
    <section className="panel information-room">
      <header className="information-header">
        <h1>{ui("信息中心")}</h1>
        <nav aria-label={ui("信息中心视图")}>
          {tabs.map(([key, label, Icon]) => (
            <button
              key={key}
              aria-pressed={tab === key}
              onClick={() => {
                if (tab !== key) navigate(key);
              }}
            >
              <Icon size={15} />
              {ui(label)}
            </button>
          ))}
        </nav>
        {fixture && (
          <label className="switch">
            <input
              type="checkbox"
              checked={demo}
              onChange={(e) => setDemo(e.target.checked)}
            />
            {ui("本地样例")}
          </label>
        )}
        <time>
          {desk.clock
            ? beijingDateTime(desk.clock).slice(0, 10) + ui(" 北京时间")
            : ui("同步中")}
        </time>
      </header>
      <ReaderProvider key={String(sample)} demo={sample} events={desk.events}>
        {tab === "live" ? (
          <EventDesk
            {...desk}
            showTrader={showTrader}
            showReport={showStory}
            key={id}
            initialSelection={id}
            events={resolved}
            sectionError={error || desk.sectionError}
          />
        ) : tab === "moves" ? (
          <MarketMoves clock={desk.clock} jump={desk.jump} open={showStory} demo={!!sample} />
        ) : tab === "news" ? (
          <NewsWatch {...p} demo={!!sample} explore={q=>navigate("all",q)} />
        ) : tab === "traders" ? (
          <TraderRoom demo={!!sample} open={showStory} jump={desk.jump}/>
        ) : tab === "brief" ? (
          <SessionBrief {...p} explore={(q) => navigate("all", q)} />
        ) : tab === "digests" ? (
          <DigestRoom jump={desk.jump} demo={!!sample} />
        ) : tab === "timing" ? (
          <WireTiming showStory={showStory} demo={!!sample}
            inspect={(feed,label,hours,at,lag)=>navigate("all",{
              ...channelFilter(feed),lag,range:"custom",since:at-hours*3600000,asof:at,
              timing:{feed,label,hours},
            })} />
        ) : (
          <NewsLibrary key={tab} {...p} view={tab} seed={seed} goBack={()=>navigate(seed.newsWatch?"news":"timing")} />
        )}
      </ReaderProvider>
    </section>
  );
}
