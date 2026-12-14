/*
 * The Studio canvas on the real ShelfGuard pipeline.
 *
 * The Trade promotions (CPG) blocks in the taxonomy are the Python blocks of usecase/usecase.yaml, one for one: a
 * canvas node whose type is "match_deductions" stands for blocks/match_deductions. A flow that holds any of them is a
 * pipeline flow: its Test run starts a dry run of the real chain on the desk API (demo/server.py) and lights each
 * node from the run's log, with the seconds the block really took. Its step panel reads /api/pipeline: the block's
 * manifest, its settings as the next run uses them (manifest, then usecase.yaml, then usecase/rules.yaml), what it
 * depends on and how it went in the latest run.
 */
import { api, useApi, type Job, type RunConfig } from "@/lib/shelfguard";
import type { Graph } from "@/lib/flow";
import { templates } from "@/data/taxonomy";
import { templateGraph } from "@/lib/intake";
import { navigate } from "@/lib/router";
import { currentSpec, startUseCase } from "@/lib/spec";

export type PipelineStep = {
  id: string;
  block: string;
  version: string;
  description: string;
  reads: string[];
  writes: string[];
  inputs: string[];
  outputs: string[];
  needs_approval: boolean;
  /** The task whose deployment its model calls use (agent, match), and that deployment ("" offline) */
  model_role?: string | null;
  model?: string;
  settings: Record<string, unknown>;
  setting_notes: Record<string, string>;
  /** The steps it waits for: a `$step.output` input, or a table that step writes and this one reads */
  after: { step: string; via: string }[];
  files: { code: string; manifest: string; test: string };
  last: null | {
    status: string;
    seconds: number;
    error: string | null;
    notes: string[];
    writes: { target: string; rows: number | null; kind: string }[];
    model_calls: number;
    /** Of those, answered from the model cache: no tokens, $0 */
    cached_calls?: number;
  };
};

export type Pipeline = {
  usecase: string;
  rules: string;
  name: string;
  description: string;
  steps: PipelineStep[];
  last_run: null | { run_id: string; started_at: string; finished_at: string; status: string; data_dir: string; dry_run: boolean; model: string };
};

/** The blocks of usecase/usecase.yaml, in the order it runs them */
export const PIPELINE_BLOCKS = [
  "load_sources",
  "read_agreements",
  "check_data_quality",
  "build_graph",
  "build_kpis",
  "match_deductions",
  "check_proof",
  "file_disputes",
  "track_outcomes",
] as const;

/** A pipeline flow's steps in the order the chain runs them: the trigger, then usecase.yaml's order, then the rest
 *  (which the chain doesn't run) as the canvas orders them */
export function pipelineOrder<N extends { type: string }>(order: N[], isTrigger: (n: N) => boolean): N[] {
  const rank = (n: N) => (isTrigger(n) ? -1 : isPipelineBlock(n.type) ? PIPELINE_BLOCKS.indexOf(n.type as (typeof PIPELINE_BLOCKS)[number]) : PIPELINE_BLOCKS.length);
  return order.map((n, i) => ({ n, i })).sort((a, b) => rank(a.n) - rank(b.n) || a.i - b.i).map((x) => x.n);
}

export const isPipelineBlock = (type: string) => (PIPELINE_BLOCKS as readonly string[]).includes(type);
export const isPipelineGraph = (g: Graph | null | undefined) => !!g && g.nodes.some((n) => isPipelineBlock(n.type));

/** The chain as the desk API describes it; null path (not a pipeline flow) reads nothing */
export const usePipeline = (on: boolean) => useApi<Pipeline>(on ? "/api/pipeline" : null);

/** Starts a dry run of the real chain with the desk's current run settings (as ShelfGuard's Run again does) */
export async function startPipeline(): Promise<Job> {
  const cfg = await api<{ defaults: RunConfig; current: RunConfig }>("/api/config").catch(() => null);
  const base = cfg ? { ...cfg.defaults, ...(cfg.current?.source ? cfg.current : {}) } : {};
  return api<Job>("/api/run", { method: "POST", body: base });
}

export const readJob = () => api<Job>("/api/job");

/** Each block's line in the run log: "[5/9] kpis  build_kpis  ok  4.07s …", keyed by block name */
export function blockProgress(log: string[]): Record<string, { status: string; seconds: number | null; error?: string }> {
  const out: Record<string, { status: string; seconds: number | null; error?: string }> = {};
  let last = "";
  for (const line of log) {
    const m = /^\[\d+\/\d+\]\s+\S+\s+(\S+)\s+(\S+)(?:\s+([\d.]+)s)?/.exec(line);
    if (m) {
      last = m[1];
      out[last] = { status: m[2], seconds: m[3] ? Number(m[3]) : null };
      continue;
    }
    const err = /^\s+error:\s*(.+)$/.exec(line);
    if (err && last && out[last]) out[last].error = err[1];
  }
  return out;
}

/** Opens ShelfGuard in the Studio: a Trade promotions (CPG) use case whose canvas is usecase/usecase.yaml. When the
 *  Studio already holds it, it just goes there; another draft is replaced only once the person says so */
export function openPipelineInStudio() {
  const spec = currentSpec();
  if (!isPipelineGraph(spec?.graph)) {
    if (spec && !window.confirm(`Open ShelfGuard in the Studio? It replaces the Studio's current draft, "${spec.title}".`)) return;
    const t = templates.find((x) => x.id === "shelfguard");
    if (!t) return;
    startUseCase({
      kind: t.kind,
      area: t.area,
      values: {
        goal: "Dispute promotion deductions the retailer did not earn, and send the rest to an analyst with a brief",
        decision: "per deduction line: file a dispute · send to an analyst · hold for review data · leave alone",
        approver: "Trade finance analyst",
        guardrails: ["Dry run first: nothing leaves until approved", "Auto-file only under the limit (₹2,00,000)", "Max 6 agent steps per line"],
        target: "Outbox · dry run first",
      },
      touched: ["goal", "decision", "approver", "guardrails", "target"],
      subjects: t.subjectAreas,
      subjectsPicked: true,
      title: "ShelfGuard",
      owner: "Trade finance analyst",
      graph: templateGraph(t),
      stage: "draft",
    });
  }
  navigate("/");
}
