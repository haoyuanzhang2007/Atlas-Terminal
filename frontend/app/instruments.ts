import catalog from "../instruments.json";
import { base } from "./types";

const instruments: Record<
  string,
  { name: string; base_alias?: string; aliases: string[]; group: string; featured: boolean }
> = catalog;
export const symbols = Object.keys(instruments);
export const primarySymbol = symbols[0];
export const secondarySymbol = symbols[1] ?? primarySymbol;

export function instrumentName(symbol: string) {
  return instruments[symbol]?.name ?? symbol;
}

export function isContractBase(symbol: string, unit: unknown) {
  return (
    !!unit &&
    (unit === base(symbol) || unit === instruments[symbol]?.base_alias)
  );
}


export const popular = symbols.filter(s => instruments[s].featured);
export function groupOf(symbol: string) { return instruments[symbol]?.group; }
export function matchesContract(symbol: string, query: string) {
  const entry = instruments[symbol];
  const text = [symbol, entry.name, ...entry.aliases].join(" ").toLowerCase();
  return query.toLowerCase().trim().split(/\s+/).every(s => text.includes(s));
}

// Accept old codes only when restoring desktop preferences and bookmarks.
// Keep all order and subscription inputs on the current catalog.
export function desktopSymbol(value: unknown): string | undefined {
  if (typeof value !== "string") return;
  const code = value.replace(/-USDT-SWAP$/, "USDT");
  return symbols.includes(code) ? code : undefined;
}
