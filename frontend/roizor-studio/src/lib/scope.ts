/*
 * The master filter: the retailers and months every ShelfGuard page, question and run covers.
 *
 * One value for the whole workspace, kept in this browser. Reads of the filtered endpoints carry it as
 * ?retailers=R01,R02&from=2026-01&to=2026-06 and the chat and runs send it in their body, so the server reads only the
 * slice – the pages, the chat's tools, the model's context and the pipeline all cost what the slice holds.
 */
import { useSyncExternalStore } from "react";

export type Scope = { retailers: string[]; from: string; to: string };
export const EVERYTHING: Scope = { retailers: [], from: "", to: "" };

/** The time frame's quick choices; months count back from the latest month the data holds, not from today */
export type Preset = "all" | "last1" | "last3" | "last6" | "last12" | "ytd" | "custom" | `year:${string}`;

const KEY = "roizor-shelfguard-scope";
const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;

function clean(s: Partial<Scope> | null | undefined): Scope {
  const retailers = [...new Set((s?.retailers ?? []).filter((r) => typeof r === "string" && r.trim()))].sort();
  const from = typeof s?.from === "string" && MONTH.test(s.from) ? s.from : "";
  const to = typeof s?.to === "string" && MONTH.test(s.to) ? s.to : "";
  return from && to && from > to ? { retailers, from: to, to: from } : { retailers, from, to };
}

function read(): Scope {
  try {
    return clean(JSON.parse(localStorage.getItem(KEY) ?? "null"));
  } catch {
    return EVERYTHING;
  }
}

let current: Scope = read();
const listeners = new Set<() => void>();

export function setScope(next: Partial<Scope>) {
  current = clean({ ...current, ...next });
  try {
    if (isEverything(current)) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, JSON.stringify(current));
  } catch {
    /* private mode: the filter still holds for this tab */
  }
  listeners.forEach((l) => l());
}
export const clearScope = () => setScope(EVERYTHING);

export function useScope(): Scope {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => current,
  );
}
export const getScope = () => current;

export const isEverything = (s: Scope) => !s.retailers.length && !s.from && !s.to;

/** retailers=R01,R02&from=2026-01&to=2026-06, or "" for everything */
export function scopeQuery(s: Scope): string {
  const q = new URLSearchParams();
  if (s.retailers.length) q.set("retailers", s.retailers.join(","));
  if (s.from) q.set("from", s.from);
  if (s.to) q.set("to", s.to);
  return q.toString();
}

/** The body field the chat and a run send: null when the filter is off */
export const scopeBody = (s: Scope) => (isEverything(s) ? null : s);

/** The endpoints that read only the filter's slice; a single line or agreement opens whatever the filter */
const SCOPED = new Set(["/api/overview", "/api/deductions", "/api/agreements", "/api/kpis", "/api/visits", "/api/faq"]);
export function withScope(path: string, s: Scope): string {
  const [base, query = ""] = path.split("?");
  if (!SCOPED.has(base) || isEverything(s)) return path;
  return `${base}?${[query, scopeQuery(s)].filter(Boolean).join("&")}`;
}

/* ---------- months ---------- */

export function addMonths(month: string, n: number): string {
  const [y, m] = month.split("-").map(Number);
  const i = y * 12 + (m - 1) + n;
  return `${Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`;
}

/** The span a preset stands for, counted back from `last`, the latest month with data */
export function presetSpan(p: Preset, last: string): { from: string; to: string } {
  if (p === "all" || !last) return { from: "", to: "" };
  if (p.startsWith("year:")) {
    const y = p.slice(5);
    return { from: `${y}-01`, to: `${y}-12` };
  }
  const back = { last1: 1, last3: 3, last6: 6, last12: 12 }[p as "last1"];
  if (back) return { from: addMonths(last, 1 - back), to: last };
  if (p === "ytd") return { from: `${last.slice(0, 4)}-01`, to: last };
  return { from: "", to: "" };
}

/** Which preset a span is, so the picker shows it by name */
export function presetOf(s: Scope, last: string, years: string[]): Preset {
  if (!s.from && !s.to) return "all";
  for (const p of ["last1", "last3", "last6", "last12", "ytd", ...years.map((y) => `year:${y}`)] as Preset[]) {
    const span = presetSpan(p, last);
    if (span.from === s.from && span.to === s.to) return p;
  }
  return "custom";
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** 2026-03 -> Mar 2026 */
export const monthName = (m: string) => (MONTH.test(m) ? `${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}` : m);

/** The span in words: "Jan 2026 – Mar 2026", "from Jul 2026", "All time" */
export function spanText(s: Scope): string {
  if (s.from && s.to) return s.from === s.to ? monthName(s.from) : `${monthName(s.from)} – ${monthName(s.to)}`;
  if (s.from) return `From ${monthName(s.from)}`;
  if (s.to) return `Up to ${monthName(s.to)}`;
  return "All time";
}

/** The retailers in words: "All retailers", "MoreMart", "MoreMart, DailyNeeds", "12 retailers" */
export function retailerText(s: Scope, names: Record<string, string>): string {
  if (!s.retailers.length) return "All retailers";
  if (s.retailers.length <= 2) return s.retailers.map((r) => names[r] || r).join(", ");
  return `${s.retailers.length} retailers`;
}
