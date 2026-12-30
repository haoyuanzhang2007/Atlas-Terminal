import type { EventItem } from "./types";

type PublicFeed = { items: EventItem[]; state: string; sources: string[] };
type Delta = {
  from: string;
  to: string;
  state: string;
  items: (EventItem | number)[];
};
const tag = /^W\/"[a-f0-9]{64}"$/;

export function refreshReaders(version?: string) {
  window.dispatchEvent(
    new CustomEvent("atlas:event-change", { detail: version }),
  );
}

// Replacements are entire public rows. Reusing an index for a different
// event, source, or an earlier feed version must never produce a partial list.
export function nextWire(
  before: unknown,
  version: string,
  change: unknown,
): { version: string; value: PublicFeed } | null {
  const feed = before as PublicFeed,
    p = change as Delta;
  if (
    !feed ||
    !p ||
    typeof p.to !== "string" ||
    !tag.test(p.to) ||
    p.from !== version ||
    !tag.test(version) ||
    !Array.isArray(feed.items) ||
    feed.items.length > 224 ||
    !Array.isArray(feed.sources) ||
    !Array.isArray(p.items) ||
    p.items.length > 224 ||
    (p.state !== "active" && p.state !== "not_configured") ||
    p.items.length > 0 !== (p.state === "active")
  )
    return null;
  const items: EventItem[] = [],
    unique = new Set<string>();
  let changed = 0;
  for (const part of p.items) {
    const reuse = typeof part === "number";
    if (
      reuse &&
      (!Number.isInteger(part) || part < 0 || part >= feed.items.length)
    )
      return null;
    if (!reuse && ++changed > 12) return null;
    const row = reuse ? feed.items[part] : part;
    if (
      !row ||
      typeof row.source !== "string" ||
      !feed.sources.includes(row.source) ||
      typeof row.id !== "string" ||
      !row.id ||
      typeof row.title !== "string" ||
      typeof row.symbol !== "string" ||
      !Number.isSafeInteger(row.published) ||
      !Number.isSafeInteger(row.received)
    )
      return null;
    const id = row.source + "/" + row.id;
    if (unique.has(id)) return null;
    unique.add(id);
    items.push(row);
  }
  return { version: p.to, value: { ...feed, state: p.state, items } };
}
