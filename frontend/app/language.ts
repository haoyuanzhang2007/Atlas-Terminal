"use client";

import { useSyncExternalStore } from "react";
import english from "./en.json";

export type Language = "zh-CN" | "en";
const labels: Record<string, string> = english;
const listeners = new Set<() => void>();
const cacheKey = "atlas.language";
const endpoint = "/api/v1/settings/language";
let selected: Language = "zh-CN";
let revision = 0;
let saving = false;

export function language() { return selected; }

export function useLanguage() {
  return useSyncExternalStore(
    subscribe, language, () => "zh-CN" as Language,
  );
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => { listeners.delete(notify); };
}

// Translate presentation labels only. Identifiers, form values, articles, notes
// and model output are kept in their original form.
export function ui(value: string): string {
  return selected === "en" ? englishLabel(value) : value;
}

export function englishLabel(value: string): string {
  if (typeof value !== "string" || !/[\u3400-\u9fff]/.test(value)) return value;
  const key = value.trim().replace(/\s+/g, " ");
  if (!Object.hasOwn(labels, key)) return value;
  return value.replace(value.trim(), () => labels[key]);
}

function valid(value: unknown): value is Language {
  return value === "zh-CN" || value === "en";
}

function apply(value: Language) {
  selected = value;
  document.documentElement.lang = value;
  document.title = ui("Atlas Terminal · 市场工作台");
  for (const notify of listeners) notify();
}

async function request(next?: Language) {
  const response = await fetch(endpoint, {
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
    ...(next && {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ language: next }),
    }),
  });
  if (!response.ok) throw Error("Language service unavailable");
  const { language } = await response.json();
  if (!valid(language) || (next && language !== next)) throw Error("Invalid language");
  return language;
}

async function sync(next?: Language) {
  if (saving) return;
  const id = ++revision;
  saving = !!next;
  try {
    const value = await request(next);
    if (id !== revision) return;
    apply(value);
    try { localStorage.setItem(cacheKey, value); } catch { /* Server remains authoritative. */ }
  } finally {
    if (id === revision) saving = false;
  }
}

export function switchLanguage() {
  return sync(selected === "en" ? "zh-CN" : "en");
}

export function followLanguage() {
  try {
    const cached = localStorage.getItem(cacheKey);
    if (valid(cached)) apply(cached);
  } catch { /* Storage may be disabled. */ }
  const refresh = () => {
    if (!document.hidden) void sync().catch(() => { /* Keep last known preference. */ });
  };
  const changed = (event: StorageEvent) => {
    if (event.key === cacheKey) refresh();
  };
  refresh();
  window.addEventListener("storage", changed);
  document.addEventListener("visibilitychange", refresh);
  const interval = window.setInterval(refresh, 30000);
  return () => {
    clearInterval(interval);
    window.removeEventListener("storage", changed);
    document.removeEventListener("visibilitychange", refresh);
  };
}
