"use client";

import { useEffect, useState } from "react";

type Model = {
  id: string;
  label: string;
  default: boolean;
  efforts: string[];
  default_effort: string;
};
type Catalog = { models: Model[]; refreshing?: boolean };
type Snapshot = { value: Catalog | null; error: boolean };
const empty: Snapshot = { value: null, error: false };

export function useModelCatalog(open: boolean) {
  const [state, setState] = useState<Snapshot>(empty);
  useEffect(() => {
    if (!open) {
      setState(empty);
      return;
    }
    let timer: ReturnType<typeof setTimeout>,
      active: AbortController | undefined;
    let failures = 0;
    function stop() {
      clearTimeout(timer);
      active?.abort();
      active = undefined;
    }
    async function read() {
      stop();
      if (document.hidden) {
        setState(empty);
        return;
      }
      const request = new AbortController();
      active = request;
      try {
        const response = await fetch("/api/v1/assistant/models", {
          cache: "no-store",
          signal: AbortSignal.any([request.signal, AbortSignal.timeout(18000)]),
        });
        if (!response.ok) throw Error();
        const value: Catalog = await response.json();
        if (
          !Array.isArray(value.models) ||
          !value.models.length ||
          value.models.some(
            (m) =>
              !m ||
              typeof m.id !== "string" ||
              !m.id ||
              typeof m.label !== "string" ||
              !Array.isArray(m.efforts),
          )
        )
          throw Error();
        if (request.signal.aborted) return;
        failures = 0;
        setState({ value, error: false });
        // A stale picker is usable while the server checks the same account.
        // A real question also validates the requested model inside its own session.
        timer = setTimeout(read, value.refreshing ? 1500 : 90000);
      } catch {
        if (request.signal.aborted) return;
        setState({ value: null, error: true });
        timer = setTimeout(
          read,
          Math.min(30000, 6000 * 2 ** Math.min(3, failures++)),
        );
      }
    }
    document.addEventListener("visibilitychange", read);
    void read();
    return () => {
      document.removeEventListener("visibilitychange", read);
      stop();
    };
  }, [open]);
  return open ? state : empty;
}
