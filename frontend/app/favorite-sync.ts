import { desktopSymbol, symbols } from "./instruments";

const MIGRATED = "atlas.favorites.binance.imported.v1";
const LOCAL = "atlas.favorites";

export function savedFavorites(): string[] {
  try {
    const value = JSON.parse(localStorage.getItem(LOCAL) || "[]");
    return Array.isArray(value)
      ? [
          ...new Set(
            value.map(item => desktopSymbol(item) ?? item).filter(
              (item): item is string => typeof item === "string" && !!item,
            ),
          ),
        ]
      : [];
  } catch {
    return [];
  }
}

export function rememberFavorites(items: string[], complete = false) {
  try {
    localStorage.setItem(LOCAL, JSON.stringify(items));
    if (complete) localStorage.setItem(MIGRATED, "1");
  } catch {
    // Keep using the session's React state if persistent storage is blocked.
  }
}

export async function loadContracts(response: Response) {
  if (!response.ok) throw Error();
  const items: unknown = await response.json();
  if (
    !Array.isArray(items) ||
    !items.every((x) => typeof x === "string" && symbols.includes(x))
  )
    throw Error();
  return [...new Set<string>(items)];
}

export async function syncFavorites(saved: string[], signal: AbortSignal) {
  const path = "/api/v1/workspace/favorites";
  let oldBrowser = false;
  try {
    oldBrowser = localStorage.getItem(MIGRATED) !== "1";
  } catch {
    // No readable local list to migrate.
  }
  let contracts = await loadContracts(
    await fetch(path, { cache: "no-store", signal }),
  );
  const missing = saved.filter(
    (s) => symbols.includes(s) && !contracts.includes(s),
  );
  if (oldBrowser && missing.length && !signal.aborted) {
    // The legacy endpoint never overwrites a user decision already recorded on the server.
    contracts = await loadContracts(
      await fetch(path + "/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(missing),
        signal,
      }),
    );
  }
  return [...saved.filter((s) => !symbols.includes(s)), ...contracts];
}
