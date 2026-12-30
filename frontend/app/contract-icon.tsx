import { base } from "./types";

export function ContractIcon({ symbol }: { symbol: string }) {
  return <span className="coin contract-icon" aria-hidden="true" style={{
    display: "inline-grid", placeItems: "center", background: "var(--line)",
    borderRadius: "50%", width: 29, height: 29, fontSize: 11, fontWeight: 700
  }}>{base(symbol).slice(0, 2)}</span>;
}
