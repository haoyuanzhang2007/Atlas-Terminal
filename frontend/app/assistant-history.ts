// No cleartext prompts, replies, keys or account identifiers in Web Storage.
const store = "atlas.analysis.session.v1";
const encoder = new TextEncoder();

export type Access = { scope: string | null; key?: string };

async function secret(grant: Access) {
  if (!grant.scope || !grant.key || !/^[a-f0-9]{64}$/.test(grant.key)) throw Error();
  const bytes = Uint8Array.from(grant.key.match(/../g)!, (pair) => parseInt(pair, 16));
  return crypto.subtle.importKey("raw", bytes, "AES-GCM", false, ["encrypt", "decrypt"]);
}

function base64(bytes: Uint8Array) {
  let raw = "";
  for (let i = 0; i < bytes.length; i += 8192) raw += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(raw);
}
function decode(s: string) {
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
}

export function clearHistory() {
  try {
    sessionStorage.removeItem(store);
  } catch {
    /* private sessions can block storage */
  }
}

export async function readHistory(grant: Access): Promise<unknown> {
  const data = sessionStorage.getItem(store);
  if (!data || !grant.scope) return null;
  const { iv, blob } = JSON.parse(data);
  const raw = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: decode(iv), additionalData: encoder.encode(grant.scope) },
    await secret(grant),
    decode(blob),
  );
  return JSON.parse(new TextDecoder().decode(raw));
}

export async function writeHistory(grant: Access, value: unknown, current: () => boolean) {
  if (!grant.scope) return;
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const raw = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: encoder.encode(grant.scope) },
    await secret(grant),
    encoder.encode(JSON.stringify(value)),
  );
  if (current())
    sessionStorage.setItem(store, JSON.stringify({ iv: base64(iv), blob: base64(new Uint8Array(raw)) }));
}
