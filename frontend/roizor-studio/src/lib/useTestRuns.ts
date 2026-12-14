/*
 * Test runs: walk the flow's steps in run order, one after another, timing each. Every run is kept, newest first,
 * for the run panel.
 *
 * A flow of sample blocks runs on sample data: nothing real runs, each step takes a believable time for its kind (an
 * AI step longest), and a step that's off, still needs input, or is the failure path is skipped.
 *
 * A flow built on the ShelfGuard blocks (src/lib/pipeline.ts) runs for real: it starts a dry run of
 * usecase/usecase.yaml on the desk API and follows its log, so each node lights up as its Python block finishes,
 * with the time it really took. Nothing leaves a dry run.
 */
import { useEffect, useRef, useState } from "react";
import { defOf, needsOf, runOrder, type FlowNode, type Graph, type StepKind } from "@/lib/flow";
import { blockProgress, isPipelineBlock, isPipelineGraph, pipelineOrder, readJob, startPipeline } from "@/lib/pipeline";
import { refreshAll } from "@/lib/shelfguard";

export type StepRunStatus = "queued" | "running" | "done" | "skipped" | "failed";

export type StepRun = {
  id: string;
  title: string;
  kind: StepKind;
  status: StepRunStatus;
  /** When it started, in ms from the start of the run */
  at?: number;
  /** How long it took, in ms */
  ms?: number;
  /** Why it was skipped */
  reason?: string;
};

export type TestRun = {
  n: number;
  startedAt: number;
  status: "running" | "passed" | "skipped" | "failed";
  /** "pipeline": the real Python chain ran, on the desk API */
  source?: "sample" | "pipeline";
  /** One line on what ran, or why it stopped */
  note?: string;
  steps: StepRun[];
  /** Total time, once done */
  ms?: number;
};

/** A stable number from a step's id, so a step takes about the same time on every run */
const hash = (s: string) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);

function durationOf(n: FlowNode): number {
  const k = defOf(n).kind;
  const wobble = (hash(n.id) % 100) / 100;
  if (k === "trigger") return 11;
  if (k === "ai") return Math.round(1300 + wobble * 300);
  if (k === "check") return Math.round(180 + wobble * 160);
  if (k === "approval") return Math.round(520 + wobble * 200);
  return Math.round(90 + wobble * 330);
}

function skipReason(n: FlowNode, g: Graph): string | null {
  if (n.off) return "Switched off";
  if (defOf(n).kind === "exception") return "Only runs on failure";
  // A test run starts from the sample payload, so the trigger fires even before its schedule is set
  if (defOf(n).kind === "trigger") return null;
  const needs = needsOf(n, g);
  return needs.length ? needs[0].replace(/^Set: /, "Needs ").replace(/^Connect it to the flow$/, "Not connected") : null;
}

export const fmtMs = (ms: number) => (ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(2)}s`);

export function useTestRuns(graph: Graph) {
  const [runs, setRuns] = useState<TestRun[]>([]);
  const timer = useRef<number | undefined>(undefined);
  /** The flow the last run ran on: once it changes, the canvas stops showing that run's results */
  const [ranOn, setRanOn] = useState<Graph | null>(null);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const running = runs[0]?.status === "running";

  const update = (n: number, f: (r: TestRun) => TestRun) => setRuns((rs) => rs.map((r) => (r.n === n ? f(r) : r)));

  /** The real chain: start it, then read its log until it ends */
  const startReal = (order: FlowNode[], n: number, startedAt: number) => {
    const finish = (status: TestRun["status"], note: string) => update(n, (r) => ({ ...r, status, note, ms: Date.now() - startedAt }));
    const apply = (state: string, log: string[]) => {
      const progress = blockProgress(log);
      const generating = state === "generating";
      // The first block without a line yet is the one running
      const next = order.find((s) => isPipelineBlock(s.type) && !s.off && !progress[s.type]);
      const live = state === "running" || generating;
      update(n, (r) => ({
        ...r,
        steps: r.steps.map((x) => {
          const node = order.find((s) => s.id === x.id);
          if (!node) return x;
          const kind = defOf(node).kind;
          if (kind === "trigger") return { ...x, status: generating ? "running" : "done", at: 0, ms: generating ? undefined : x.ms ?? Date.now() - startedAt };
          if (!isPipelineBlock(node.type)) return x;
          const p = progress[node.type];
          if (p) {
            const ok = p.status === "ok";
            return { ...x, status: ok ? "done" : "failed", ms: p.seconds != null ? Math.round(p.seconds * 1000) : 0, reason: ok ? undefined : p.error ?? `Ended ${p.status}` };
          }
          return { ...x, status: live && !generating && next?.id === node.id ? "running" : "queued" };
        }),
      }));
      return progress;
    };
    setRuns((rs) =>
      rs.map((r) =>
        r.n !== n
          ? r
          : {
              ...r,
              steps: r.steps.map((x) => {
                const node = order.find((s) => s.id === x.id)!;
                const kind = defOf(node).kind;
                if (kind === "trigger" || isPipelineBlock(node.type)) return { ...x, reason: node.off ? "Switching off doesn't skip a Python block: usecase.yaml runs every one" : undefined };
                return { ...x, status: "skipped", ms: 0, reason: kind === "exception" ? "Only runs on failure" : "Not a block in usecase.yaml" };
              }),
            },
      ),
    );
    const poll = async () => {
      try {
        const job = await readJob();
        const progress = apply(job.state, job.log);
        if (job.state === "running" || job.state === "generating") {
          timer.current = window.setTimeout(poll, 600);
          return;
        }
        refreshAll();
        const failed = Object.values(progress).some((p) => p.status !== "ok");
        if (job.state === "failed" || failed) finish("failed", job.error || "A block failed: its step says why. Nothing left the run.");
        else if (job.already) {
          // The desk didn't start it: the same run, with the model, already finished. The steps show that run.
          const when = new Date(job.already.finished_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
          finish("passed", `Already finished at ${when} with the same data, settings, rules, code and models, so it wasn't run again and no model tokens were used. The steps show that run; ShelfGuard's Run & prove › Run anyway repeats it.`);
        } else {
          const real = order.filter((s) => isPipelineBlock(s.type)).length;
          const set = job.seed != null ? `fresh data from seed ${job.seed}` : "the data folder";
          finish("passed", `Ran the ${real} Python blocks of usecase/usecase.yaml on ${set}, as a dry run: nothing left the run. ShelfGuard shows the results.`);
        }
      } catch (e) {
        finish("failed", (e as Error).message);
      }
    };
    startPipeline()
      .then(() => {
        timer.current = window.setTimeout(poll, 300);
      })
      .catch((e: Error) => finish("failed", e.message));
  };

  const start = () => {
    if (running) return;
    const g = graph;
    const real = isPipelineGraph(g);
    // The real chain runs in usecase.yaml's order, so its run lists the steps that way
    const order = real ? pipelineOrder(runOrder(g), (s) => defOf(s).kind === "trigger") : runOrder(g);
    const n = (runs[0]?.n ?? 0) + 1;
    const startedAt = Date.now();
    setRanOn(g);

    setRuns((rs) => [{ n, startedAt, status: "running", source: real ? "pipeline" : "sample", steps: order.map((s) => ({ id: s.id, title: s.title, kind: defOf(s).kind, status: "queued" })) }, ...rs]);
    if (real) {
      startReal(order, n, startedAt);
      return;
    }
    let clock = 0;
    let skipped = 0;
    const step = (i: number) => {
      if (i >= order.length) {
        update(n, (r) => ({ ...r, status: skipped ? "skipped" : "passed", ms: clock }));
        return;
      }
      const s = order[i];
      const reason = skipReason(s, g);
      if (reason) {
        if (defOf(s).kind !== "exception") skipped++;
        update(n, (r) => ({ ...r, steps: r.steps.map((x, j) => (j === i ? { ...x, status: "skipped", at: clock, ms: 0, reason } : x)) }));
        timer.current = window.setTimeout(() => step(i + 1), 120);
        return;
      }
      const ms = durationOf(s);
      const at = clock;
      update(n, (r) => ({ ...r, steps: r.steps.map((x, j) => (j === i ? { ...x, status: "running", at } : x)) }));
      // Real time, a little shorter for the long ones, so a run takes a few seconds
      timer.current = window.setTimeout(() => {
        clock += ms;
        update(n, (r) => ({ ...r, steps: r.steps.map((x, j) => (j === i ? { ...x, status: "done", ms } : x)) }));
        step(i + 1);
      }, Math.min(1200, Math.max(140, ms)));
    };
    step(0);
  };

  const latest = runs[0];
  const current = latest && (latest.status === "running" || ranOn === graph) ? latest : null;
  /** Each step's state in the run the canvas shows */
  const stepState: Record<string, { status: StepRunStatus; ms?: number }> = {};
  for (const s of current?.steps ?? []) if (s.status !== "queued") stepState[s.id] = { status: s.status, ms: s.ms };

  return { runs, running, start, current, stepState, tested: !!current && current.status !== "running" && current.status !== "failed" };
}
