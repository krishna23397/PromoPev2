/*
 * ShelfGuard's data: the Python desk API (demo/server.py, proxied at /api by vite.config.ts), its types, the hooks that
 * read it, the run job, number formats, and the workspace menu – its places, and the order you've dragged them into.
 *
 * Nothing here decides a finding. The rules run in Python; this file only reads what they produced.
 */
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useScope, withScope, type Scope } from "./scope";

/* ---------- Types: what the API returns ---------- */

export type Route = "auto_filed" | "analyst" | "review_data" | "none";

export type Score = {
  match_accuracy: number;
  match_hits: number;
  with_agreement: number;
  finding_accuracy: number;
  finding_hits: number;
  planted: number;
  auto_rate: number;
  auto_hits: number;
  valid_filed: number;
  evidence_gaps: number;
  passed: boolean;
};

export type RunConfig = {
  source: "generate" | "folder" | "connector" | "raw";
  /** With source "connector": the saved connector the run reads first (Configure) */
  connector_id?: string;
  seed: number;
  folder: string;
  match_method: "normalized" | "literal" | "fuzzy" | "fuzzy_basic" | "agentic" | "llm" | "cascade";
  guard_references: boolean;
  auto_file_limit_inr: number | null;
  method: "rules" | "agent";
  agent_case_cap: number;
  agent_step_cap: number;
  use_model: boolean;
  /** agentic matching: the model may be asked about the lines no free method can be trusted with */
  llm_approved?: boolean;
  data_quality_gate: boolean;
  /** The master filter: the run reads only these retailers and months; null runs everything */
  scope?: Scope | null;
  /** Start it even when the same run already finished (repeated model answers then come from the cache) */
  force?: boolean;
};
/** Agentic matching before it runs: who answers each line, how sure, and what the model would cost */
export type MatchRoute = {
  deduction_id: string;
  retailer_id: string;
  reference_text: string;
  literal: string;
  normalized: string;
  fuzzy: string;
  answer: string;
  answered_by: "rules" | "fuzzy" | "model";
  confidence: number;
  reason: string;
  evidence: string;
  needs_model: boolean;
};
export type MatchPlan = {
  folder: string;
  /** The master filter the plan read, in words */
  scope: string;
  /** The lines approval would send, by retailer: invoices and money */
  by_retailer: { retailer_id: string; retailer: string; lines: number; invoices: number; amount: number }[];
  threshold: number;
  model: string;
  approved_in_rules: boolean;
  max_cost_usd: number;
  summary: { lines: number; bands: Record<string, number>; answered_by: Record<string, number>; needs_model: number; why: Record<string, number> };
  estimate: { lines: number; calls: number; input_tokens: number; output_tokens: number; cost_usd: number | null; priced: boolean };
  lines: MatchRoute[];
};
/** Which deployment each task uses, "" when offline */
/** What the master filter can pick: each retailer with its lines and money, and every month with a line */
export type ScopeRetailer = { id: string; name: string; lines: number; amount: number; disputable: number };
export type ScopeChoices = { retailers: ScopeRetailer[]; months: string[]; first: string; last: string; as_of_date: string | null };
export type ModelLabels = { default: string; agent: string; match: string; chat: string; judge: string };
/** Model name without the provider: "azure:gpt-6.2-sol" -> "gpt-6.2-sol" */
export const modelName = (label: string | undefined) => (label ?? "").replace(/^[^:]+:/, "");

/** A case to browse by: a finding of the statement, or one of its planted cases; `note` says what it means */
export type CaseGroup = { key: string; group: string; title: string; note?: string; count: number; example: string | null };

export type Overview = {
  seed: number | null;
  as_of_date: string;
  limit: number;
  data_dir: string;
  /** Lines in the master filter, and in the whole ledger */
  deductions: number;
  all_deductions?: number;
  scope?: Scope & { text: string };
  visits: number;
  sales: number;
  agreements: number;
  filed: number;
  filed_inr: number;
  analyst: number;
  analyst_inr: number;
  review_data: number;
  valid: number;
  valid_inr: number;
  scored: boolean;
  cases: CaseGroup[];
  score: Score | null;
  score_error: string;
  missed: number;
  config: RunConfig;
  run: { status: string; error: string | null; model: string; model_calls: number; cost_usd: number; steps: { step_id: string; block: string; status: string; seconds: number }[]; data_dir: string } | null;
  model_provider: string;
};

export type DeductionRow = {
  deduction_id: string;
  agreement_ids: string[];
  finding: string;
  reason: string;
  disputable_amount: number;
  route: Route;
  amount: number;
  retailer_id: string;
  /** The month the line is for, as written (2026-03-01) */
  period_start?: string;
  missed: boolean;
};

export type Check = { title: string; status: "pass" | "fail" | "skip" | string; detail: string };
export type Terms = {
  agreement_id: string;
  files: string[];
  retailer_id: string;
  promo_code: string;
  mechanic: string;
  dates: string;
  fee: number;
  threshold_pct: number;
  shelf_share?: number | null;
  stores: string[];
  changed: Record<string, string>;
};
export type VisitRow = { visit_id: string; store_id: string; date: string; display: boolean | null; shelf: number | null; price: boolean | null; out_of_stock: boolean | null; notes: string; cited: boolean };

/** A data error a held line rests on: where it is, the row itself, why it counts for this line, and the fix */
export type DataIssue = {
  kind: string;
  file: string;
  line: number | null;
  record: string;
  detail: string;
  meaning: string;
  fields: [string, string][];
  bad_field: string;
  why: string;
  fix: string;
  /** What the page can fix in place; null: fix it at the source */
  fix_form:
    | { type: "cell"; column: string; old: string; input: "percent" | "bool" | "date" | "store" }
    | { type: "delete_copy"; lines: number[] }
    | { type: "terms"; fields: string[]; suggest: Record<string, string> }
    | null;
};

export type DeductionDetail = DeductionRow & {
  evidence: { source: string; id: string; quote: string | null }[];
  sales_context: string;
  data_quality: string;
  signals: string[];
  analyst_brief: string;
  data_issues?: DataIssue[];
  held_always?: boolean;
  brief_by?: "model" | "rules";
  invoice_id: string;
  date: string;
  period_start: string;
  period_end: string;
  stores_cited: string;
  reference_text: string;
  injection: boolean;
  matched_by: string;
  story: string;
  checks: Check[];
  route_text: string;
  terms: Terms[];
  visits: VisitRow[];
  visit_total: number;
  sales_units: number;
  unknown_shops: string[];
  cleaned_note: string | null;
  miss: { expected: Record<string, unknown>; got: Record<string, unknown> } | null;
};

export type AgreementSummary = {
  agreement_id: string;
  files: string[];
  has_base: boolean;
  retailer_id: string;
  retailer: string;
  promo_code: string;
  mechanic: string;
  start_date: string;
  end_date: string;
  monthly_fee_inr: string;
  deductions: number;
  disputable_inr: number;
};

export type AgreementDetail = {
  agreement_id: string;
  documents: { file: string; text: string; terms: Record<string, string> }[];
  deductions: { deduction_id: string; retailer_id: string; amount: number; finding: string; reason: string; disputable_amount: number; route: Route; period_start?: string }[];
  disputable_inr: number;
};

export type QualityIssue = {
  file: string;
  line: number | null;
  id: string;
  kind: string;
  severity: "error" | "warn" | "info";
  detail: string;
  impact: string;
  agreement_ids: string;
  store_id: string;
  month: string;
  route: string;
};
export type Quality = {
  gate: "on" | "off";
  route: string;
  note: string;
  issues: QualityIssue[];
  summary: { file: string; kind: string; severity: string; count: number; impact: string }[];
};

export type Metrics = {
  questions: number;
  by_mode: Record<string, number>;
  planners: Record<string, number>;
  latency_ms: { p50: number; p95: number; max: number };
  model_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  cache_hit_rate: number;
  refused: number;
  ungrounded: number;
  guard_events: number;
  tools: Record<string, number>;
  recent: Record<string, unknown>[];
  budget?: Budget;
};

export type BenchmarkMethod = {
  method: string;
  ran: boolean;
  why?: string;
  match_accuracy?: number;
  finding_accuracy?: number;
  valid_filed?: number;
  passed?: boolean;
  wall_s?: number;
  cpu_s?: number;
  cpu_pct?: number;
  peak_mb?: number;
  ms_per_line?: number;
  model_calls?: number;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number;
  failure_modes?: Record<string, number>;
  misses?: number;
};
export type Benchmark = {
  deductions?: number;
  model?: string | null;
  machine?: { python: string; platform: string; cpus: number };
  methods?: BenchmarkMethod[];
  best?: string;
  recovery?: Record<string, unknown>[] | Record<string, unknown>;
  judge?: Record<string, unknown> | null;
};

export type Rules = { rules: Record<string, unknown>; version: string };

export type ChatChart = { type: "bar" | "scatter"; x: string; y: string; label?: string; id?: string; points?: Record<string, unknown>[] };
export type ChatAnswer = {
  mode: "ask" | "inspect";
  title: string;
  text: string;
  rows: Record<string, unknown>[];
  chart: ChatChart | null;
  citations: { source: string; id: string; quote?: string }[];
  tools: { tool: string; args: Record<string, unknown>; ms: number; rows: number; cached: boolean }[];
  refused: boolean;
  metrics: { planner: string; latency_ms: number; model_calls: number; input_tokens: number; output_tokens: number; cost_usd: number; cache_hit: boolean; grounded?: boolean };
  versions: Record<string, string>;
  guard: string[];
  trace_id: string;
  /** Who answered: faq and rules_first and cache cost nothing; budget = the AI budget was spent, the rules answered */
  route?: "faq" | "rules_first" | "rules" | "model" | "cache" | "budget" | "limit" | "guard" | string;
  /** Set when the assistant is not sure, instead of guessing: why, where to look instead, what to try */
  unsure?: { reason: "no_data" | "numbers" | "no_match"; message: string; look: { label: string; path: string }[]; try: string[] } | null;
  /** The chat's question limit was reached: this answer is the notice */
  limit_reached?: boolean;
  /** What this chat has used so far, this answer included */
  session?: SessionUsage;
  /** The context window this answer had: recent turns, a summary of older ones, what the chat remembers */
  context?: { window_turns: number; turns: number; summary: string; remembered: Record<string, string>; from_question: Record<string, string>; tokens: number; max_tool_calls: number; rows_to_model: number };
  /** How the answer was reached, step by step, from what actually ran */
  steps?: string[];
};

/** One chat's usage: the question counter and the cost receipt */
export type SessionUsage = {
  asked: number;
  answers: number;
  model_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  cache_hits: number;
  free_answers: number;
  limit: number;
  left: number | null;
};

/** The Playground's ready-made questions, answered from the data with no model */
export type Faqs = { faqs: { id: string; topic: string; question: string; title: string; text: string; rows: number }[]; count: number; scope: string; data_version: string };

export type Budget = { day: BudgetPeriod; month: BudgetPeriod; reached: boolean };
export type BudgetPeriod = { cap_usd: number; spent_usd: number; left_usd: number | null; reached: boolean };

/** Set when the run was not started because the same run already finished */
export type AlreadyFinished = { finished_at: string; model: string | null; model_calls: number; cost_usd: number };
/* ---------- Store visits against the till ---------- */

export type Citation = { source: string; id: string; quote: string | null };
export type VisitCheck = { kind: string; label: string; severity: "error" | "warn" | "info"; explain: string; count: number };
export type FlaggedVisit = {
  visit_id: string;
  store_id: string;
  date: string;
  agreement_id: string;
  mechanic: string;
  display_present: string;
  promo_price_seen: string;
  out_of_stock: string;
  shelf_share_pct: string;
  rep_notes: string;
  rep_id: string;
  problems: { kind: string; detail: string }[];
  evidence: Citation[];
  deductions: string[];
};
export type KpiRetailer = {
  retailer_id: string;
  retailer: string;
  lines: number;
  deducted_inr: number;
  filed_inr: number;
  analyst_inr: number;
  valid_inr: number;
  unearned_pct: number | null;
  compliance_pct: number | null;
  store_months: number;
  oos_rate_pct: number | null;
  median_lift_pct: number | null;
};
export type KpiDeal = {
  agreement_id: string;
  retailer: string;
  mechanic: string;
  start: string;
  end: string;
  fee_inr: number;
  stores: number;
  compliance_pct: number | null;
  before_per_week: number | null;
  during_per_week: number | null;
  lift_pct: number | null;
};
export type KpiStore = {
  store_id: string;
  retailer: string;
  region: string;
  months_failed: number;
  months_checked: number;
  compliance_pct: number | null;
  out_of_stock_months: number;
};
export type Kpis = {
  as_of_date: string | null;
  scored: boolean;
  headline: {
    deducted_inr: number;
    lines: number;
    filed_inr: number;
    filed_lines: number;
    analyst_inr: number;
    analyst_lines: number;
    unearned_pct: number | null;
    compliance_pct: number | null;
    store_months: number;
    oos_rate_pct: number | null;
    visits: number;
    median_lift_pct: number | null;
    deals_with_lift: number;
    deals_without_baseline: number;
    deals: number;
  };
  retailers: KpiRetailer[];
  months: { month: string; store_months: number; compliance_pct: number | null }[];
  deals: KpiDeal[];
  weakest_stores: KpiStore[];
  baseline_weeks: number;
};
export type VisitsReview = {
  checks: VisitCheck[];
  totals: {
    visits: number;
    stores_visited: number;
    flagged: number;
    out_of_stock_ticked: number;
    zero_sales_weeks: number;
    price_cut_weeks: { below_list: number; at_or_above_list: number };
    deals_with_promo_price: number;
  };
  visits: FlaggedVisit[];
  stock: { agreement_id: string; store_id: string; product_id: string; week: string; units: number; evidence: Citation }[];
};

export type Job = { state: "idle" | "generating" | "running" | "done" | "failed" | string; log: string[]; error: string; seed: number | null; already?: AlreadyFinished | null };
/** "14 Dec, 10:42" for the time a run finished */
export const finishedAt = (iso: string) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

/* ---------- Reading the API ---------- */

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export async function api<T>(path: string, init?: { method?: "GET" | "POST"; body?: unknown }): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      method: init?.method ?? "GET",
      cache: "no-store",
      headers: init?.body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
    });
  } catch {
    throw new ApiError("The ShelfGuard API isn't answering. Start it with: python -m uv run python demo/server.py", 0);
  }
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const msg = (data as { error?: string } | null)?.error;
    throw new ApiError(msg || (res.status === 404 ? "Not found" : res.status >= 500 ? "The ShelfGuard API isn't answering. Start it with: python -m uv run python demo/server.py" : `Request failed (${res.status})`), res.status);
  }
  return data as T;
}

/* ---------- Configure: uploads and connectors ---------- */

export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;
export type SchemaCheck = { id: string; title: string; status: "pass" | "fail"; detail: string };
export type UploadResult = {
  ok: boolean;
  folder: string | null;
  name: string;
  bytes: number;
  checks: SchemaCheck[];
  files: { name: string; bytes: number }[];
  skipped: { name: string; why: string }[];
};
export type ConnectorProperty = {
  key: string;
  label: string;
  type: "text" | "number" | "secret" | "select" | "switch" | "path";
  required?: boolean;
  default?: string | number | boolean;
  options?: string[];
  hint?: string;
};
export type ConnectorKind = { label: string; description: string; properties: ConnectorProperty[] };
export type Connector = { id: string; kind: string; name: string; properties: Record<string, string | number | boolean>; secrets_set: string[] };
export type Connectors = { kinds: Record<string, ConnectorKind>; connectors: Connector[]; data_dir: string; max_upload_mb: number };
export type ConnectorTest = { ok: boolean; detail: string; checks?: SchemaCheck[]; folder?: string };

/** Sends the files to /api/upload as a form, reporting the bytes sent as they go (fetch can't report upload progress).
 *  Each file's name is its path in the chosen folder, so agreements/ and _key/ can be told apart on the server */
export type PickedFile = { file: File; path: string };
export function uploadFiles(files: PickedFile[], onProgress: (sent: number, total: number) => void): Promise<UploadResult> {
  const form = new FormData();
  for (const f of files) form.append("files", f.file, f.path);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded, e.total);
    xhr.onerror = () => reject(new ApiError("The upload stopped: the ShelfGuard API isn't answering.", 0));
    xhr.onload = () => {
      let data: (UploadResult & { error?: string }) | null = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        data = null;
      }
      if (xhr.status >= 200 && xhr.status < 300 && data) resolve(data);
      else reject(new ApiError(data?.error || `The upload failed (${xhr.status})`, xhr.status));
    };
    xhr.send(form);
  });
}

/* A run (or a rule change) makes everything read again: one counter every reader depends on */
let version = 0;
const refreshers = new Set<() => void>();
export function refreshAll() {
  version += 1;
  refreshers.forEach((l) => l());
}
function useVersion() {
  return useSyncExternalStore(
    (l) => {
      refreshers.add(l);
      return () => refreshers.delete(l);
    },
    () => version,
  );
}

/** `stale`: the data shown is the previous read's, while the new one loads (a moment; nothing blanks meanwhile) */
export type Loaded<T> = { data: T | null; error: string; loading: boolean; stale: boolean; reload: () => void };

/**
 * GET a path; null skips it. Reads again after every run. While a new path loads, the last data stays on screen
 * (marked stale) instead of a skeleton: opening the next line, typing a search or changing the filter never blanks the
 * page, which is what made it flicker. A skeleton shows only on the very first read.
 */
export function useApi<T>(rawPath: string | null): Loaded<T> {
  const v = useVersion();
  // The master filter rides on every read of a filtered endpoint, so a page reads only its slice
  const scope = useScope();
  const path = rawPath ? withScope(rawPath, scope) : null;
  // `path` here is the path the data was read from
  const [state, setState] = useState<{ data: T | null; error: string; loading: boolean; path: string | null }>({ data: null, error: "", loading: !!path, path: null });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) return;
    let live = true;
    setState((s) => (s.loading && !s.error ? s : { ...s, error: "", loading: true }));
    api<T>(path)
      .then((data) => live && setState({ data, error: "", loading: false, path }))
      .catch((e: Error) => live && setState((s) => ({ data: s.path === path ? s.data : null, error: e.message, loading: false, path })));
    return () => {
      live = false;
    };
  }, [path, v, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  if (!path) return { data: null, error: "", loading: false, stale: false, reload };
  const stale = state.path !== path;
  return { data: state.data, error: stale ? "" : state.error, loading: state.loading || stale, stale: stale && state.data != null, reload };
}

/* ---------- The run job ---------- */

export const STEPS = [
  { id: "sources", name: "Load sources" },
  { id: "agreements", name: "Read deals" },
  { id: "quality", name: "Data quality" },
  { id: "links", name: "Link the data" },
  { id: "kpis", name: "Sales lift" },
  { id: "matched", name: "Match" },
  { id: "proof", name: "Check proof" },
  { id: "filed", name: "File disputes" },
  { id: "outcomes", name: "Track outcomes" },
] as const;

export const running = (j: Job | null) => !!j && (j.state === "generating" || j.state === "running");

/** Which steps have finished, read off the log's "[3/9] quality … ok 0.66s" lines */
export function stepProgress(log: string[]) {
  const done: Record<string, { status: string; seconds: number }> = {};
  for (const line of log) {
    const m = /^\[(\d+)\/(\d+)\]\s+(\S+)\s+\S+\s+(\S+)\s+([\d.]+)s/.exec(line);
    if (m) done[m[3]] = { status: m[4], seconds: Number(m[5]) };
  }
  return done;
}

/** Polls the job while one runs; when it ends, everything reads again */
export function useJob() {
  const [job, setJob] = useState<Job | null>(null);
  const was = useRef(false);
  const poll = useCallback(async () => {
    try {
      const j = await api<Job>("/api/job");
      setJob(j);
      const now = running(j);
      if (was.current && !now) refreshAll();
      was.current = now;
      return now;
    } catch {
      return false;
    }
  }, []);
  useEffect(() => {
    let stop = false;
    let timer = 0;
    const loop = async () => {
      const busy = await poll();
      if (!stop) timer = window.setTimeout(loop, busy ? 800 : 5000);
    };
    loop();
    return () => {
      stop = true;
      window.clearTimeout(timer);
    };
  }, [poll]);
  const start = useCallback(
    async (config: Partial<RunConfig>) => {
      const j = await api<Job>("/api/run", { method: "POST", body: config });
      was.current = true;
      setJob(j);
      window.setTimeout(poll, 400);
      return j;
    },
    [poll],
  );
  return { job, start, poll };
}

/* ---------- Words and numbers ---------- */

const inrFmt = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const numFmt = new Intl.NumberFormat("en-IN");
export const inr = (v: number | null | undefined) => inrFmt.format(Number(v) || 0);
export const num = (v: number | null | undefined) => numFmt.format(Number(v) || 0);
/** ₹86.1 L, ₹1.2 Cr: lakh and crore, as Indian finance reads them */
/**
 * A figure's level against its criterion: on track, worth watching, or needs action. Colour is never the only cue:
 * the figure is written out, a tile adds an icon, and the hover names the level and the criterion.
 */
export type Level = "ok" | "watch" | "act";
export const LEVEL_LABEL: Record<Level, string> = { ok: "On track", watch: "Watch", act: "Act" };
/** Higher is better: `good` or more is on track, `watch` or more is worth watching, less needs action */
export const higher = (v: number | null | undefined, good: number, watch: number): Level | undefined =>
  v == null || Number.isNaN(v) ? undefined : v >= good ? "ok" : v >= watch ? "watch" : "act";
/** Lower is better: `good` or less is on track, `watch` or less is worth watching, more needs action */
export const lower = (v: number | null | undefined, good: number, watch: number): Level | undefined =>
  v == null || Number.isNaN(v) ? undefined : v <= good ? "ok" : v <= watch ? "watch" : "act";

export function inrShort(v: number) {
  const a = Math.abs(v);
  if (a >= 1e7) return `₹${(v / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `₹${(v / 1e5).toFixed(1)} L`;
  return inr(v);
}
export const pct = (v: number | null | undefined, digits = 1) => `${((Number(v) || 0) * 100).toFixed(digits)}%`;

export const ROUTE_LABEL: Record<string, string> = { auto_filed: "Filed", analyst: "Needs a person", review_data: "Review data", none: "Left alone" };
export const ROUTE_TONE: Record<string, "success" | "warning" | "danger" | "neutral"> = { auto_filed: "success", analyst: "warning", review_data: "danger", none: "neutral" };
/**
 * The statement's finding rules, by its own names, in the order it checks them: the first that applies decides.
 * Each finding the answer key can hold is here once: no_agreement and insufficient_evidence go to the analyst,
 * the four invalid reasons dispute the full amount, over_fee (partial) disputes the deduction minus the fee.
 */
export const FINDING_RULES: { key: string; label: string; finding: string; rule: string }[] = [
  { key: "no_agreement", label: "No agreement", finding: "No agreement · to the analyst", rule: "Rule 1: no agreement matches the deduction." },
  { key: "duplicate", label: "Duplicate", finding: "Invalid · full amount", rule: "Rule 2: it repeats an earlier deduction with the same set of matched agreements and the same period." },
  { key: "outside_dates", label: "Outside dates", finding: "Invalid · full amount", rule: "Rule 3: the deduction's period is outside the agreement's dates, as amended." },
  { key: "wrong_stores", label: "Wrong stores", finding: "Invalid · full amount", rule: "Rule 4: it cites stores that are not in the agreement." },
  { key: "insufficient_evidence", label: "Insufficient evidence", finding: "Insufficient evidence · to the analyst", rule: "Rule 5: fewer than half the agreement's stores were visited during the deduction's period." },
  { key: "below_compliance", label: "Below compliance", finding: "Invalid · full amount", rule: "Rule 6: the period's compliance rate is below the agreed threshold." },
  { key: "over_fee", label: "Over fee", finding: "Partial · deduction minus the fee", rule: "Rule 7: the deduction is more than the monthly fee." },
  { key: "valid", label: "Valid", finding: "Valid · not disputed", rule: "No finding rule applies." },
];
const RULE_BY_KEY = Object.fromEntries(FINDING_RULES.map((r) => [r.key, r]));
export const REASON_LABEL: Record<string, string> = Object.fromEntries(FINDING_RULES.map((r) => [r.key, r.label]));
export const reasonLabel = (r: string) => REASON_LABEL[r] ?? r.replace(/_/g, " ");
/** Which rule decided the line: its reason when it has one (invalid, partial), else its finding */
const ruleKey = (row: { reason: string; finding: string }) => row.reason || row.finding;
/** The finding in the statement's words: Duplicate, Over fee, No agreement, Valid… */
export const findingLabel = (row: { reason: string; finding: string }) => reasonLabel(ruleKey(row));
/** The pill's hover: the finding and what the rule says, as the statement writes it */
export const findingHint = (row: { reason: string; finding: string }) => {
  const r = RULE_BY_KEY[ruleKey(row)];
  return r ? `${r.finding}. ${r.rule}` : `${row.finding} ${row.reason}`.trim();
};
export const humanize = (k: string) => k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

/** Data columns in the words a CPG trade-marketing team uses; any other column is humanized */
const COLUMN_LABELS: Record<string, string> = {
  agreement_id: "Deal",
  amount_inr: "Amount (₹)",
  complete_pct: "Complete visits (%)",
  compliance_pct: "Stores that kept the deal (%)",
  compliance_threshold_pct: "Needed (%)",
  complied: "Kept the deal",
  contradictions: "Notes that contradict",
  cost_usd: "Cost ($)",
  cpu_s: "CPU time (s)",
  deal_months: "Months on a deal",
  deduction_id: "Deduction",
  deductions: "Deductions",
  disputable_inr: "Can dispute (₹)",
  end_date: "Ends",
  in_force: "In force",
  last_visit: "Last visit",
  mechanic: "Promotion type",
  monthly_fee_inr: "Monthly fee (₹)",
  months_checked: "Months checked",
  months_failed: "Months the deal was missed",
  months_unvisited: "Deal months with no visit",
  months_visited: "Months visited",
  oos: "Out of stock",
  oos_rate_pct: "Visits out of stock (%)",
  oos_reported: "Out of stock reported",
  out_of_stock: "Out of stock",
  out_of_stock_visits: "Visits out of stock",
  partial_inr: "Deducted above the fee (₹)",
  partial_lines: "Lines above the fee",
  promo_code: "Promo code",
  rep_id: "Field rep",
  reps: "Field reps",
  retailer_id: "Retailer",
  route: "Where it went",
  score: "Visit quality score",
  shelf_share_pct: "Shelf share (%)",
  start_date: "Starts",
  store_id: "Store",
  store_months: "Store-months",
  units: "Units sold",
  valid_filed: "Valid lines filed",
  visits: "Visits",
  wall_s: "Time (s)",
};
export const columnLabel = (k: string) => COLUMN_LABELS[k] ?? humanize(k);

/* ---------- The workspace menu ---------- */

export type SectionId =
  | "overview"
  | "kpis"
  | "configure"
  | "analyst"
  | "review-data"
  | "deductions"
  | "disputes"
  | "agreements"
  | "visits"
  | "quality"
  | "rules"
  | "run"
  | "research"
  | "metrics"
  | "ask";

export type NavGroupId = "recover" | "data" | "prove";
export const NAV_GROUPS: { id: NavGroupId; title: string }[] = [
  { id: "recover", title: "Recover" },
  { id: "data", title: "Data & rules" },
  { id: "prove", title: "Run & prove" },
];

const ORDER_KEY = "roizor-shelfguard-menu";
type Order = Record<NavGroupId, SectionId[]>;
export const DEFAULT_ORDER: Order = {
  recover: ["overview", "analyst", "review-data", "deductions", "disputes", "agreements"],
  data: ["visits", "quality", "rules"],
  prove: ["run", "research", "metrics"],
};

function readOrder(): Order {
  try {
    const raw = JSON.parse(localStorage.getItem(ORDER_KEY) || "null") as Partial<Order> | null;
    if (!raw) return DEFAULT_ORDER;
    // Keep only known places, each once; anything new since the order was saved goes at its group's end
    const out = {} as Order;
    for (const g of NAV_GROUPS) {
      const saved = (raw[g.id] ?? []).filter((id) => DEFAULT_ORDER[g.id].includes(id));
      out[g.id] = [...new Set([...saved, ...DEFAULT_ORDER[g.id]])];
    }
    return out;
  } catch {
    return DEFAULT_ORDER;
  }
}

let order: Order = readOrder();
const orderListeners = new Set<() => void>();
const saveOrder = (next: Order) => {
  order = next;
  try {
    localStorage.setItem(ORDER_KEY, JSON.stringify(next));
  } catch {
    /* storage blocked: the order lasts for this visit */
  }
  orderListeners.forEach((l) => l());
};

/** The menu's order: drag a place within its group (or press Alt+↑/↓ on it) to move it; Reset puts it back */
export function useMenuOrder() {
  const current = useSyncExternalStore(
    (l) => {
      orderListeners.add(l);
      return () => orderListeners.delete(l);
    },
    () => order,
  );
  const move = useCallback((group: NavGroupId, from: SectionId, to: SectionId | null, after = false) => {
    const list = order[group].filter((id) => id !== from);
    const at = to ? list.indexOf(to) + (after ? 1 : 0) : list.length;
    list.splice(at < 0 ? list.length : at, 0, from);
    saveOrder({ ...order, [group]: list });
  }, []);
  const step = useCallback((group: NavGroupId, id: SectionId, by: -1 | 1) => {
    const list = [...order[group]];
    const i = list.indexOf(id);
    const j = i + by;
    if (i < 0 || j < 0 || j >= list.length) return;
    [list[i], list[j]] = [list[j], list[i]];
    saveOrder({ ...order, [group]: list });
  }, []);
  const reset = useCallback(() => saveOrder(DEFAULT_ORDER), []);
  const custom = JSON.stringify(current) !== JSON.stringify(DEFAULT_ORDER);
  return { order: current, move, step, reset, custom };
}

/** /shelfguard/<section>/<id> */
export function parsePath(path: string): { section: SectionId; id: string | null } {
  const [, , section, id] = path.split("/");
  const known: SectionId[] = ["overview", "kpis", "configure", "analyst", "review-data", "deductions", "disputes", "agreements", "visits", "quality", "rules", "run", "research", "metrics", "ask"];
  // Inspect ShelfGuard was taken out: an old link to it opens Ask ShelfGuard
  if (section === "inspect") return { section: "ask", id: null };
  return { section: known.includes(section as SectionId) ? (section as SectionId) : "overview", id: id ? decodeURIComponent(id) : null };
}
export const sectionPath = (section: SectionId, id?: string | null) => `/shelfguard/${section}${id ? `/${encodeURIComponent(id)}` : ""}`;
