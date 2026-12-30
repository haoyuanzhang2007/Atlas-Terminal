// Only session-local timing values are kept. No wall-clock sync or extra network origin.
import type { Depth } from "./data";

type Sample = {
  local: number;
  source: number;
  worker: number;
  link: number | null;
  end: number | null;
};
type Echo = { seq: number; received: number };
type Sync = { local: number; offset: number; rtt: number };
type Snapshot = {
  at: number;
  clock_echo?: Echo;
  depth?: Pick<Depth, "symbol" | "received" | "book">;
};

function summarize(values: Array<number | null>) {
  const list = values
    .filter((x): x is number => x !== null && Number.isFinite(x) && x >= 0)
    .sort((a, b) => a - b);
  return {
    count: list.length,
    median: list[Math.ceil(list.length / 2) - 1] ?? null,
    p95: list[Math.ceil(list.length * 0.95) - 1] ?? null,
  };
}

export class StreamTiming {
  private requests = 0;
  private lastSent = 0;
  private supported = false;
  private estimates: Sync[] = [];
  private clock: number | null = null;
  private buffer: Sample[] = [];
  private symbol = "";
  private lastBook = 0;

  probe(local: number) {
    this.lastSent = local;
    return ++this.requests;
  }

  due(local: number) {
    return (
      this.supported &&
      local - this.lastSent >= (this.estimates.length < 2 ? 3500 : 20000)
    );
  }

  private best(local: number) {
    this.estimates = this.estimates.filter((x) => local - x.local < 65000);
    return this.estimates.reduce<Sync | null>(
      (best, x) => (!best || x.rtt < best.rtt ? x : best),
      null,
    );
  }

  now(local: number) {
    return this.clock !== null ? Math.round(this.clock + local) : null;
  }

  receive(packet: Snapshot, local: number, chart: string | null) {
    const sent = packet.at;
    if (!Number.isSafeInteger(sent) || sent <= 0) return this.now(local);
    const echo = packet.clock_echo;
    if (
      echo &&
      this.requests &&
      echo.seq === this.requests &&
      Number.isSafeInteger(echo.received) &&
      sent >= echo.received
    ) {
      this.supported = true;
      // Subtract work between reading the probe and writing this snapshot.
      // The best recent RTT minimizes the bias from local queues and long tasks.
      const rtt = local - this.lastSent - (sent - echo.received);
      if (rtt >= 0 && rtt <= 3000) {
        this.estimates.push({ local, rtt, offset: sent + rtt / 2 - local });
      }
    }
    let sync = this.best(local);
    const age = sync && local + sync.offset - sent;
    if (age !== null && (age < -100 || age > 12000)) {
      this.estimates = [];
      sync = null;
    }
    this.clock = sync ? Math.max(sent - local, sync.offset) : sent - local;
    const instant = this.now(local)!;
    if (this.symbol !== (chart || "")) {
      this.symbol = chart || "";
      this.buffer = [];
      this.lastBook = 0;
    }
    const item = packet.depth;
    if (
      chart &&
      item?.symbol === chart &&
      item.book.ts > this.lastBook &&
      Number.isSafeInteger(item.received)
    ) {
      this.lastBook = item.book.ts;
      this.buffer.push({
        local,
        source: item.received - item.book.ts,
        worker: sent - item.received,
        link: sync ? instant - sent : null,
        end: sync ? instant - item.book.ts : null,
      });
      if (this.buffer.length > 800) this.buffer.shift();
    }
    return instant;
  }

  read(local: number) {
    const sync = this.best(local);
    this.buffer = this.buffer.filter((x) => local - x.local <= 60000);
    return {
      symbol: this.symbol,
      rtt: sync?.rtt ?? null,
      source: summarize(this.buffer.map((x) => x.source)),
      worker: summarize(this.buffer.map((x) => x.worker)),
      link: summarize(this.buffer.map((x) => x.link)),
      end: summarize(this.buffer.map((x) => x.end)),
    };
  }
}

export type StreamReport = ReturnType<StreamTiming["read"]>;
