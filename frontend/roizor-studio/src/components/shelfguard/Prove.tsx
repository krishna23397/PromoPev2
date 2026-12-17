/*
 * Run & prove.
 * - Run pipeline: set up a run (fresh data or a folder, matching, guard, limit, rules or agent, model, gate), start it,
 *   and watch the nine blocks finish one by one, with the log.
 * - Research & proof: which matching technique is best, measured – accuracy, latency, CPU, memory, model calls and cost
 *   per method – how each one fails, what a better method recovers, the judge, and the pass test against the key.
 * - AI metrics: the assistant's latency, cache hits, model calls, tokens, cost, refusals and tool use.
 */
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { NumberInput } from "@/components/ui/number-input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { TextField } from "@/components/ui/text-field";
import { Icon } from "@/components/studio/Icon";
import { ChartColumnIcon, ClockIcon, CpuIcon, FlaskIcon, GaugeIcon, MicroscopeIcon, PlayIcon, ScanSearchIcon, ShieldCheckIcon, WalletIcon, WorkflowIcon } from "@/lib/icons";
import { openPipelineInStudio } from "@/lib/pipeline";
import { navigate } from "@/lib/router";
import { STEPS, api, inr, higher, lower, modelName, num, pct, running, sectionPath, stepProgress, useApi, type Benchmark, type BenchmarkMethod, type BudgetPeriod, type Connectors, type Job, type MatchPlan, type Metrics, type ModelLabels, type Overview, type RunConfig, type ScopeChoices, type Score } from "@/lib/shelfguard";
import { isEverything, retailerText, scopeBody, spanText, useScope, type Scope } from "@/lib/scope";
import { AlreadyDone, BarChart, DataTable, ErrorBox, Kpi, Section, StatusIcon } from "./parts";
import { MetricsSkeleton, ResearchSkeleton, RunSkeleton } from "./Skeleton";

type ConfigResponse = { defaults: RunConfig; current: RunConfig; model_provider: string; models?: ModelLabels; data_dir: string; demo_data: string };

/** "Agent gpt-6.2-sol · matching gpt-6-luna": which deployment each task of the run uses */
function modelsLine(m: ModelLabels | undefined, provider: string) {
  if (!m?.default) return `Provider: ${provider}`;
  const agent = modelName(m.agent);
  const match = modelName(m.match);
  return agent === match ? `${provider}: ${agent}` : `Agent ${agent} · matching ${match}`;
}

/* ---------- Run pipeline ---------- */

export function RunView({ job, onRun }: { job: Job | null; onRun: (c: Partial<RunConfig>) => Promise<void> }) {
  const cfg = useApi<ConfigResponse>("/api/config");
  const conn = useApi<Connectors>("/api/connectors");
  const [form, setForm] = useState<RunConfig | null>(null);
  const [err, setErr] = useState("");
  // The master filter: on, the run reads only its slice (on by default while a filter is set)
  const scope = useScope();
  const filtered = !isEverything(scope);
  const [onlyFilter, setOnlyFilter] = useState(true);
  const choices = useApi<ScopeChoices>("/api/scope");
  const names = Object.fromEntries((choices.data?.retailers ?? []).map((r) => [r.id, r.name]));
  const runScope = filtered && onlyFilter ? scopeBody(scope) : null;
  useEffect(() => {
    if (cfg.data && !form) setForm({ ...cfg.data.defaults, ...(cfg.data.current?.source ? cfg.data.current : {}) });
  }, [cfg.data, form]);
  if (cfg.error) return <ErrorBox error={cfg.error} />;
  if (!cfg.data || !form) return <RunSkeleton />;
  const provider = cfg.data.model_provider;
  const busy = running(job);
  const set = <K extends keyof RunConfig>(k: K, v: RunConfig[K]) => setForm((f) => (f ? { ...f, [k]: v } : f));
  const start = async () => {
    setErr("");
    try {
      // The page's run handler asks for the model approval when it is needed (useModelApproval)
      await onRun({ ...form, scope: runScope });
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const progress = stepProgress(job?.log ?? []);
  const doneCount = Object.keys(progress).length;

  return (
    <>
      <Section title="Set up the run" icon={PlayIcon} aside={<Badge tone="neutral">Dry run: nothing leaves</Badge>}>
        <div className="sg-form">
          <div className="sg-form__full">
            <SegmentedControl<RunConfig["source"]>
              aria-label="Data"
              value={form.source}
              onChange={(v) => set("source", v)}
              options={[
                { value: "generate", label: "Fresh data from a seed" },
                { value: "folder", label: "A folder in the shared schema" },
                { value: "connector", label: "A connector" },
                { value: "raw", label: "Raw exports (standardize first)" },
              ]}
            />
          </div>
          {form.source === "generate" ? (
            <NumberInput label="Seed" value={form.seed} min={0} max={999999} onValueChange={(v) => set("seed", v ?? 42)} hint={`Written to ${cfg.data.demo_data}, with 32 planted data-quality faults.`} />
          ) : form.source === "connector" ? (
            <Select
              label="Connector"
              value={form.connector_id ?? ""}
              onChange={(v) => set("connector_id", v)}
              placeholder={conn.data?.connectors.length ? "Pick a connector" : "None yet: add one on Configure"}
              options={(conn.data?.connectors ?? []).map((c) => ({ value: c.id, label: c.name, description: `${conn.data?.kinds[c.kind]?.label ?? c.kind}: read first, checked, then run` }))}
            />
          ) : (
            <TextField
              label={form.source === "raw" ? "Raw exports folder" : "Folder"}
              value={form.folder}
              onChange={(e) => set("folder", e.target.value)}
              placeholder={form.source === "raw" ? "data/silos" : "data/out or the other team's folder"}
              hint={form.source === "raw" ? "ERP, finance, field app and DMS exports: standardized first (Configure shows the mapping). Needs ingest.enabled on Rules." : "A folder with no _key/ is run but not scored."}
            />
          )}
          <Select
            label="Matching"
            value={form.match_method}
            onChange={(v) => set("match_method", v as RunConfig["match_method"])}
            options={[
              { value: "normalized", label: "Normalized codes (best)", description: "Codes with spaces allowed, else shops and month" },
              { value: "literal", label: "Exact text only", description: "Misses a code split by a space" },
              { value: "agentic", label: "Agentic (free first, model when unsure)", description: "Rules and fuzzy answer what they can; the model only for the unsure lines, with approval" },
              { value: "fuzzy", label: "Fuzzy", description: "Reads scanned and garbled codes, agreement numbers and serials" },
              { value: "fuzzy_basic", label: "Fuzzy (basic)", description: "Word overlap: for comparison only" },
              { value: "cascade", label: "Cascade (rule, then model)", description: provider ? "The model sees only the uncertain lines" : "Needs a model in .env", disabled: !provider },
              { value: "llm", label: "Model on every line", description: provider ? "Batched 10 a call" : "Needs a model in .env", disabled: !provider },
            ]}
          />
          <NumberInput label="Auto-file limit" prefix="₹" value={form.auto_file_limit_inr} min={0} step={10000} onValueChange={(v) => set("auto_file_limit_inr", v)} hint="Empty uses the data's own limit (₹2,00,000)." optional />
          <div style={{ display: "grid", gap: 8 }}>
            <span className="small" style={{ fontWeight: 600 }}>Who reads the hard lines</span>
            <SegmentedControl<RunConfig["method"]>
              aria-label="Who reads the hard lines"
              value={form.method}
              onChange={(v) => set("method", v)}
              options={[
                { value: "agent", label: "Rules + agent brief" },
                { value: "rules", label: "Rules only" },
              ]}
            />
          </div>
          {form.method === "agent" && (
            <>
              <NumberInput label="Lines the agent reads" value={form.agent_case_cap} min={0} max={200} onValueChange={(v) => set("agent_case_cap", v ?? 12)} />
              <NumberInput label="Tool calls per line" value={form.agent_step_cap} min={1} max={20} onValueChange={(v) => set("agent_step_cap", v ?? 6)} />
            </>
          )}
          <div className="sg-form__full" style={{ display: "flex", flexWrap: "wrap", gap: "12px 28px" }}>
            <Switch label="Strip notes that try to steer the match" checked={form.guard_references} onChange={(e) => set("guard_references", e.target.checked)} />
            <Switch label="Data-quality gate" description="Hold lines that rest on an error for Review data" checked={form.data_quality_gate} onChange={(e) => set("data_quality_gate", e.target.checked)} />
            <Switch label="Use the model from .env" description={provider ? modelsLine(cfg.data.models, provider) : "No MODEL_PROVIDER set: runs offline"} checked={form.use_model && !!provider} disabled={!provider} onChange={(e) => set("use_model", e.target.checked)} />
          </div>
          {form.match_method === "agentic" && (
            <div className="sg-form__full">
              <MatchPlanPanel folder={form.source === "folder" ? form.folder : ""} scope={runScope} />
            </div>
          )}
          {filtered && (
            <div className="sg-form__full">
              <Switch
                label={`Only the filter: ${retailerText(scope, names)} · ${spanText(scope)}`}
                description="The blocks, and the model, read only these retailers and months. Every finding rule reads lines of one retailer and one month, so these lines get the same result as in a full run; every other line keeps its last result."
                checked={onlyFilter}
                onChange={(e) => setOnlyFilter(e.target.checked)}
              />
            </div>
          )}
          <div className="sg-form__full sg-form__actions">
            <Button variant="primary" icon={<Icon icon={PlayIcon} />} loading={busy} disabled={busy} onClick={start}>
              {busy ? "Running…" : runScope ? "Run the 9 blocks on the filter" : "Run the 9 blocks"}
            </Button>
            <Button variant="ghost" onClick={() => setForm({ ...cfg.data!.defaults })} disabled={busy}>Defaults</Button>
            {err && <span className="small sev-error">{err}</span>}
          </div>
          {job?.already && !busy && (
            <div className="sg-form__full">
              <AlreadyDone already={job.already} busy={busy} onForce={() => onRun({ ...form, scope: runScope, force: true }).catch((e: Error) => setErr(e.message))} />
            </div>
          )}
        </div>
      </Section>

      <Section
        title="The pipeline"
        icon={GaugeIcon}
        aside={
          <span className="label-row">
            {job && <Badge tone={job.state === "done" ? "success" : job.state === "failed" ? "danger" : busy ? "purple" : "neutral"} dot live={busy}>{busy ? `${doneCount} of 9` : job.state}</Badge>}
            <Button variant="secondary" size="sm" icon={<Icon icon={WorkflowIcon} />} onClick={openPipelineInStudio}>
              Open in the Studio
            </Button>
          </span>
        }
      >
        <p className="small muted">The 9 blocks of usecase/usecase.yaml, in the order they run. Open in the Studio to see them as nodes, with the data each one waits for, their settings and their tests; Test run there runs this same chain.</p>
        <ol className="sg-steps">
          {STEPS.map((s, i) => {
            const got = progress[s.id];
            const now = busy && !got && i === doneCount;
            return (
              <li key={s.id} className="sg-step" data-state={got ? (got.status === "ok" ? "done" : "failed") : now ? "now" : undefined}>
                <span className="sg-step__n">
                  <StatusIcon status={got?.status ?? "skip"} />
                  {i + 1}
                </span>
                <span className="sg-step__name">{s.name}</span>
                <span className="small muted">{got ? `${got.seconds.toFixed(2)} s` : now ? "running" : "–"}</span>
              </li>
            );
          })}
        </ol>
        {job?.error && <ErrorBox error={job.error} />}
        {job && job.log.length > 0 && <pre className="sg-log mono" aria-label="Run log">{job.log.join("\n")}</pre>}
      </Section>
    </>
  );
}

type MethodExample = { deduction_id: string; reference_text: string; got: string[]; right: string[]; why: string; confidence?: number; sent_to_model?: boolean };
type MethodEntry = { rule: string; right: number; wrong: number; lines: number; causes: { cause: string; lines: number; examples: MethodExample[] }[]; wrong_but_sent_to_model?: number; wrong_and_kept?: number; model_run?: { threshold_lines: number; calls: number; cost_usd: number; seconds: number; input_tokens: number } };
type MethodReport = {
  truth: string;
  rules: Record<string, string>;
  datasets: { data: string; folder: string; methods: Record<string, MethodEntry>; model_would_be_asked: { lines: number; calls: number; input_tokens: number; output_tokens: number; why: Record<string, number> } }[];
  model_misses: { run: string; deduction_id: string; reference_text: string; got: string[] | null; right: string[] | null; failure_mode: string; why: string }[];
};

/** Why literal, normalized, fuzzy and the model fail: real lines, grouped by what defeated each method */
function MethodExamples() {
  const r = useApi<MethodReport>("/api/method_examples");
  const [data, setData] = useState("clumsy");
  const [method, setMethod] = useState("normalized");
  if (r.error) return <ErrorBox error={r.error} />;
  if (!r.data?.datasets) return <Section title="Why each method fails, line by line" icon={ScanSearchIcon}><p className="small muted">No report yet. Run: make method-examples</p></Section>;
  const sets = r.data.datasets;
  const set = sets.find((d) => d.data === data) ?? sets[0];
  const entry = set.methods[method];
  const methods = Object.keys(set.methods);
  const ask = set.model_would_be_asked;
  return (
    <Section
      title="Why each method fails, line by line"
      icon={ScanSearchIcon}
      aside={
        <SegmentedControl<string>
          aria-label="Data"
          value={set.data}
          onChange={setData}
          options={sets.map((d) => ({ value: d.data, label: d.data === "clumsy" ? "Clumsy data" : "Clean data" }))}
        />
      }
    >
      <p className="small muted" style={{ margin: 0 }}>{r.data.truth}</p>
      <DataTable
        flat
        label="Right and wrong by method"
        rows={methods.map((m) => ({ method: m, right: set.methods[m].right, wrong: set.methods[m].wrong, rule: set.methods[m].rule }))}
        rowKey={(row) => row.method}
        selected={method}
        onRow={(row) => setMethod(row.method)}
        columns={[
          { key: "method", label: "Method", width: "150px", render: (row) => (row.method === "agentic_approved" ? "agentic + model (approved)" : row.method) },
          { key: "right", label: "Right", num: true },
          { key: "wrong", label: "Wrong", num: true },
          { key: "rule", label: "What it does", render: (row) => <span className="small">{row.rule}</span> },
        ]}
      />
      {method === "agentic" && entry?.wrong ? (
        <p className="small">{`Of agentic's ${entry.wrong} wrong free answers, ${entry.wrong_but_sent_to_model} are lines it sends to the model with approval; ${entry.wrong_and_kept} are kept without asking. It would ask about ${ask.lines} lines in ${ask.calls} calls (~${num(ask.input_tokens)} tokens in).`}</p>
      ) : null}
      {method === "agentic_approved" && entry?.model_run ? (
        <p className="small">{`With approval, the ${entry.model_run.threshold_lines} lines under the 30% confidence threshold went to the model: ${entry.model_run.calls} calls, ~${num(entry.model_run.input_tokens)} tokens in, $${entry.model_run.cost_usd.toFixed(4)}. Right goes from ${set.methods.agentic?.right ?? "?"} to ${entry.right} of ${entry.lines}; every other line stayed free (rules or fuzzy).`}</p>
      ) : null}
      {entry && entry.causes.length === 0 && <p className="small muted">{`${method} gets every line right on the ${set.data} data.`}</p>}
      {entry?.causes.map((group) => (
        <div key={group.cause} style={{ display: "grid", gap: 6 }}>
          <b className="small">{`${group.cause} · ${group.lines} lines`}</b>
          <DataTable
            flat
            label={group.cause}
            rows={group.examples}
            rowKey={(row) => row.deduction_id}
            columns={[
              { key: "deduction_id", label: "Line", width: "80px" },
              { key: "reference_text", label: "Reference", render: (row) => <span className="mono small">{row.reference_text}</span> },
              { key: "got", label: "Answered", render: (row) => row.got.join(", ") || "none" },
              { key: "right", label: "Right", render: (row) => row.right.join(", ") || "none" },
              { key: "why", label: "Why", render: (row) => <span className="small">{row.why}</span> },
            ]}
          />
        </div>
      ))}
      {r.data.model_misses.length > 0 && (
        <div style={{ display: "grid", gap: 6 }}>
          <b className="small">Where the model failed (recorded runs, not re-run)</b>
          <DataTable
            flat
            label="Model misses"
            rows={r.data.model_misses}
            rowKey={(row) => `${row.run}-${row.deduction_id}`}
            columns={[
              { key: "deduction_id", label: "Line", width: "80px" },
              { key: "reference_text", label: "Reference", render: (row) => <span className="mono small">{row.reference_text}</span> },
              { key: "got", label: "Answered", render: (row) => (row.got ?? []).join(", ") || "none" },
              { key: "right", label: "Right", render: (row) => (row.right ?? []).join(", ") || "none" },
              { key: "why", label: "Why", render: (row) => <span className="small">{row.why || row.failure_mode}</span> },
            ]}
          />
        </div>
      )}
    </Section>
  );
}

/** Agentic matching, before the run: who answers each line for free, which lines need the
 * model, and what asking it would cost. The model is called only when this is approved. */
/** The agentic plan for a folder ("" = the desk's data) and the master filter (null = everything) */
const planPath = (folder: string, scope?: Scope | null) => {
  const q = new URLSearchParams();
  if (folder.trim()) q.set("folder", folder.trim());
  if (scope?.retailers.length) q.set("retailers", scope.retailers.join(","));
  if (scope?.from) q.set("from", scope.from);
  if (scope?.to) q.set("to", scope.to);
  const text = q.toString();
  return `/api/match/plan${text ? `?${text}` : ""}`;
};

/**
 * The one way a page starts a run. A run that would call the model for agentic matching (agentic, model on, and
 * unsure lines in its folder and filter) first opens the approval dialog: the lines by retailer, their invoices and
 * money, and the cost. Every run starts unapproved unless that dialog approves it, so a repeat never reuses an approval.
 */
export function useModelApproval(launch: (c: Partial<RunConfig>) => Promise<unknown>, onError: (message: string) => void) {
  const [ask, setAsk] = useState<{ plan: MatchPlan; config: Partial<RunConfig> } | null>(null);
  const request = async (config: Partial<RunConfig>) => {
    const base = { ...config, llm_approved: false };
    if (base.match_method === "agentic" && base.use_model) {
      const plan = await api<MatchPlan>(planPath(base.source === "folder" ? base.folder ?? "" : "", base.scope));
      if (plan.model && plan.summary.needs_model > 0) {
        setAsk({ plan, config: base });
        return;
      }
    }
    await launch(base);
  };
  const go = (approved: boolean) => {
    if (!ask) return;
    const config = { ...ask.config, llm_approved: approved };
    setAsk(null);
    launch(config).catch((e: unknown) => onError(e instanceof Error ? e.message : String(e)));
  };
  const dialog = ask ? <ApproveModelDialog plan={ask.plan} onApprove={() => go(true)} onDecline={() => go(false)} onCancel={() => setAsk(null)} /> : null;
  return { request, dialog };
}

/**
 * The approval, asked when Run is pressed and before any model call: which lines would go to the model, by retailer
 * (invoices and money), and what it would cost. Approve sends only those lines; Run without the model keeps the free answers.
 */
export function ApproveModelDialog({ plan, onApprove, onDecline, onCancel }: { plan: MatchPlan; onApprove: () => void; onDecline: () => void; onCancel: () => void }) {
  const est = plan.estimate;
  const over = est.cost_usd != null && est.cost_usd > plan.max_cost_usd;
  const rows = plan.by_retailer;
  const total = rows.reduce((a, r) => ({ lines: a.lines + r.lines, invoices: a.invoices + r.invoices, amount: a.amount + r.amount }), { lines: 0, invoices: 0, amount: 0 });
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === "Escape" && onCancel();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onCancel]);
  return (
    <div className="sg-modal__backdrop" onClick={onCancel}>
      <div className="sg-modal" role="dialog" aria-modal="true" aria-labelledby="sg-approve-title" onClick={(e) => e.stopPropagation()}>
        <h2 id="sg-approve-title" className="sg-modal__title">{`Approve the model for ${plan.summary.needs_model} unsure lines?`}</h2>
        <p className="small" style={{ margin: 0 }}>
          {`${plan.scope === "every retailer, every month" ? "" : `Filter: ${plan.scope}. `}The rules and fuzzy matching answered ${num(plan.summary.lines - plan.summary.needs_model)} of ${num(plan.summary.lines)} lines for free in ${plan.folder}. These ${plan.summary.needs_model} are under the ${Math.round(plan.threshold * 100)}% confidence threshold. Nothing is sent to the model until you approve.`}
        </p>
        <DataTable
          flat
          label="Lines that would go to the model, by retailer"
          rows={[...rows, { retailer_id: "", retailer: "Total", lines: total.lines, invoices: total.invoices, amount: total.amount }]}
          rowKey={(r) => r.retailer_id || "total"}
          columns={[
            { key: "retailer", label: "Retailer", render: (r) => (r.retailer_id ? <span>{r.retailer} <span className="muted small mono">{r.retailer_id}</span></span> : <b>Total</b>) },
            { key: "invoices", label: "Invoices", num: true, render: (r) => num(r.invoices) },
            { key: "lines", label: "Lines", num: true, render: (r) => num(r.lines) },
            { key: "amount", label: "Amount", num: true, render: (r) => (r.retailer_id ? inr(r.amount) : <b>{inr(r.amount)}</b>) },
          ]}
        />
        <p className="small" style={{ margin: 0 }}>
          {`Model ${modelName(plan.model) || "from .env"}: ${est.calls} calls, ~${num(est.input_tokens)} tokens in, ~${num(est.output_tokens)} out, `}
          <b>{est.cost_usd == null ? "unpriced" : `≈ $${est.cost_usd.toFixed(4)}`}</b>
          {`. Spend limit $${plan.max_cost_usd.toFixed(2)} a run.`}
        </p>
        {over && <p className="small sev-error" style={{ margin: 0 }}>The estimate is over the spend limit (matching.llm_max_cost_usd), so the model would not be called. Raise the limit on Rules, or run without the model.</p>}
        <div className="sg-modal__actions">
          <Button variant="ghost" size="sm" onClick={onCancel}>Cancel</Button>
          <span className="sg-grow" />
          <Button variant="secondary" size="sm" onClick={onDecline}>Run without the model</Button>
          <Button variant="primary" size="sm" disabled={over} onClick={onApprove}>{`Approve and run (${plan.summary.needs_model} lines)`}</Button>
        </div>
      </div>
    </div>
  );
}

function MatchPlanPanel({ folder, scope }: { folder: string; scope: Scope | null }) {
  const plan = useApi<MatchPlan>(planPath(folder, scope));
  if (plan.error) return <ErrorBox error={plan.error} />;
  if (!plan.data) return <p className="small muted">Reading every line three ways…</p>;
  const p = plan.data;
  const by = p.summary.answered_by;
  const est = p.estimate;
  const cost = est.cost_usd == null ? "unpriced (no model in .env)" : `≈ $${est.cost_usd.toFixed(4)}`;
  const unsure = p.lines.filter((l) => l.needs_model);
  return (
    <div style={{ display: "grid", gap: 12 }}>
      <div className="report__stats">
        <Kpi label="Answered by the rules" value={num(by.rules ?? 0)} note="Code read as written, or no code and the stores and month decide" />
        <Kpi label="Answered by fuzzy" value={num(by.fuzzy ?? 0)} note="Garbled code read surely, and its deal covers the stores and month" />
        <Kpi label="Need the model" value={num(p.summary.needs_model)} note={`Confidence under ${p.threshold}: no free method can be trusted`} />
        <Kpi label="Model cost" value={est.lines ? cost : "$0"} note={est.lines ? `${est.calls} calls, ~${num(est.input_tokens)} tokens in, ~${num(est.output_tokens)} out` : "Nothing to ask"} />
      </div>
      {p.summary.needs_model > 0 && (
        <p className="small muted" style={{ margin: 0 }}>
          {`With 'Use the model from .env' on, Run asks for approval first: these ${p.summary.needs_model} lines by retailer, their invoices and amount, and the cost. Without approval the free answers stand.`}
        </p>
      )}
      {unsure.length > 0 && (
        <DataTable
          flat
          label="Lines that need the model"
          limit={12}
          rows={unsure}
          rowKey={(r) => r.deduction_id}
          columns={[
            { key: "deduction_id", label: "Line", width: "80px" },
            { key: "reference_text", label: "Reference" },
            { key: "answer", label: "Free answer", render: (r) => r.answer || "none" },
            { key: "confidence", label: "Sure", num: true, render: (r) => r.confidence.toFixed(2) },
            { key: "reason", label: "Why the model" },
          ]}
        />
      )}
    </div>
  );
}

/* ---------- Research & proof ---------- */

export function ResearchView({ overview }: { overview: Overview | null }) {
  const b = useApi<Benchmark & { recovery?: Record<string, { base_missed: number; model_recovered: number; model_calls: number }>; judge?: { ran: boolean; [k: string]: unknown } }>("/api/benchmark");
  const misses = useApi<{ score: Score | null; misses: { deduction_id: string; expected: Record<string, unknown>; got: Record<string, unknown> }[] }>("/api/misses");
  if (b.error) return <ErrorBox error={b.error} />;
  if (!b.data) return <ResearchSkeleton />;
  const methods = b.data.methods ?? [];
  if (!methods.length) return <ErrorBox error="No benchmark yet. Run: python -m research.benchmark --data-dir data/out" />;
  const ran = methods.filter((m) => m.ran);
  const best = b.data.best ?? "";
  const bestRow = ran.find((m) => m.method === best);
  const score = misses.data?.score ?? overview?.score ?? null;

  return (
    <>
      <div className="report__stats">
        <Kpi icon={FlaskIcon} label="Best technique" value={best.replace(" (chosen)", "")} note="passes the test, most accurate, then cheapest" />
        <Kpi icon={ShieldCheckIcon} label="Its match accuracy" value={pct(bestRow?.match_accuracy)} level={higher(bestRow?.match_accuracy, 0.9, 0.9)} criterion="the test needs 90% or more" note={`finding ${pct(bestRow?.finding_accuracy)} · ${bestRow?.valid_filed ?? 0} valid lines filed`} />
        <Kpi icon={ClockIcon} label="Time for every line" value={`${bestRow?.wall_s?.toFixed(3) ?? "–"} s`} note={`${bestRow?.ms_per_line ?? "–"} ms a line · ${b.data.deductions ?? ""} lines`} />
        <Kpi icon={CpuIcon} label="Cost" value={`$${(bestRow?.cost_usd ?? 0).toFixed(4)}`} note={`${bestRow?.model_calls ?? 0} model calls · ${bestRow?.cpu_s?.toFixed(3)} s CPU`} />
      </div>

      <Section title="Matching methods compared on the same deductions" icon={MicroscopeIcon} aside={<span className="small muted">{`${b.data.machine?.platform ?? ""} · ${b.data.machine?.cpus ?? ""} CPUs · model: ${b.data.model ?? "none configured"}`}</span>}>
        <DataTable<BenchmarkMethod & Record<string, unknown>>
          label="Benchmark"
          rows={methods as (BenchmarkMethod & Record<string, unknown>)[]}
          rowKey={(r) => r.method}
          selected={best}
          columns={[
            { key: "method", label: "Method", render: (r) => <b>{r.method}</b> },
            { key: "match_accuracy", label: "Match", num: true, render: (r) => (r.ran ? pct(r.match_accuracy) : <span className="muted small">{r.why ?? "not run"}</span>) },
            { key: "finding_accuracy", label: "Finding", num: true, render: (r) => (r.ran ? pct(r.finding_accuracy) : "") },
            { key: "valid_filed", label: "Valid filed", num: true, render: (r) => (r.ran ? <span className={r.valid_filed ? "sev-error" : undefined}>{r.valid_filed}</span> : "") },
            { key: "passed", label: "Pass", render: (r) => (r.ran ? <StatusIcon status={r.passed ? "pass" : "fail"} /> : "") },
            { key: "wall_s", label: "Wall s", num: true, render: (r) => (r.ran ? r.wall_s?.toFixed(3) : "") },
            { key: "cpu_s", label: "CPU s", num: true, render: (r) => (r.ran ? r.cpu_s?.toFixed(3) : "") },
            { key: "peak_mb", label: "Peak MB", num: true, render: (r) => (r.ran ? r.peak_mb : "") },
            { key: "model_calls", label: "Model calls", num: true, render: (r) => (r.ran ? r.model_calls : "") },
            { key: "cost_usd", label: "Cost $", num: true, render: (r) => (r.ran ? (r.cost_usd ?? 0).toFixed(4) : "") },
          ]}
        />
        <div className="sg-grid sg-grid--2">
          <BarChart rows={ran.map((m) => ({ method: m.method.replace(" (chosen)", ""), match: Math.round((m.match_accuracy ?? 0) * 1000) / 10 }))} x="method" y="match" label="Deductions matched to the right deal (%)" />
          <BarChart rows={ran.map((m) => ({ method: m.method.replace(" (chosen)", ""), filed: m.valid_filed ?? 0 }))} x="method" y="filed" label="Valid lines filed (must be 0)" />
        </div>
      </Section>

      <div className="sg-grid sg-grid--2">
        <Section title="Where each method goes wrong" icon={ScanSearchIcon}>
          {ran.filter((m) => Object.keys(m.failure_modes ?? {}).length).length === 0 && <p className="muted small">No misses.</p>}
          {ran
            .filter((m) => Object.keys(m.failure_modes ?? {}).length)
            .map((m) => (
              <div key={m.method} style={{ display: "grid", gap: 4 }}>
                <b className="small">{m.method}</b>
                <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
                  {Object.entries(m.failure_modes ?? {}).map(([k, v]) => (
                    <li key={k}>{`${k}: ${v}`}</li>
                  ))}
                </ul>
              </div>
            ))}
          <p className="small muted" style={{ margin: 0 }}>Every miss is in research/misses/&lt;method&gt;.jsonl with its deductions.csv line, the note, the agreement files it should have matched, and what it matched.</p>
        </Section>
        <Section title="Does a better method catch what the others miss?" icon={FlaskIcon}>
          <ul className="sg-bars">
            {Object.entries(b.data.recovery ?? {}).map(([k, v]) => (
              <li key={k} className="small">
                <b>{k}</b>: {`${v.model_recovered} of ${v.base_missed} recovered`}
                {v.model_calls ? ` · ${v.model_calls} model calls` : ""}
              </li>
            ))}
          </ul>
          <p className="small muted" style={{ margin: 0 }}>
            {b.data.judge?.ran ? "A second model judged every model miss: matcher wrong, key questionable or text insufficient." : "The judge runs when a model is set in .env: a second model labels each model miss as matcher wrong, key questionable or text insufficient (make benchmark WITH_MODEL=1)."}
          </p>
        </Section>
      </div>

      <MethodExamples />

      {score && (
        <Section title="Checked against the answer key" icon={ShieldCheckIcon} aside={<Badge tone={score.passed ? "success" : "danger"} dot>{score.passed ? "Pass" : "Fail"}</Badge>}>
          <div className="sg-tiles">
            <Tile v={`${pct(score.match_accuracy)}`} l={`right deal (${score.match_hits}/${score.with_agreement}), need 90%`} />
            <Tile v={`${pct(score.finding_accuracy)}`} l={`right finding on planted lines (${score.finding_hits}/${score.planted}), need 85%`} />
            <Tile v={`${pct(score.auto_rate)}`} l={`filed automatically (${score.auto_hits}), need 60%`} />
            <Tile v={String(score.valid_filed)} l="valid lines filed, need 0" />
            <Tile v={String(score.evidence_gaps)} l="filings without evidence, need 0" />
          </div>
          {(misses.data?.misses ?? []).length > 0 ? (
            <DataTable
              label="Lines that differ from the key"
              rows={(misses.data?.misses ?? []).map((m) => ({ deduction_id: m.deduction_id, expected: JSON.stringify(m.expected), got: JSON.stringify(m.got) }))}
              rowKey={(r) => r.deduction_id}
              onRow={(r) => navigate(sectionPath("deductions", r.deduction_id))}
            />
          ) : (
            <p className="small muted" style={{ margin: 0 }}>No line differs from the answer key.</p>
          )}
        </Section>
      )}
    </>
  );
}

const Tile = ({ v, l }: { v: string; l: string }) => (
  <div className="sg-tile">
    <b>{v}</b>
    <span>{l}</span>
  </div>
);

/* ---------- AI metrics ---------- */

/** Spent against a cap, with how much is left; past the cap the rules answer at $0 */
function BudgetKpi({ label, b, after }: { label: string; b: BudgetPeriod; after: string }) {
  const spent = `$${b.spent_usd.toFixed(4)}`;
  if (!b.cap_usd) return <Kpi icon={WalletIcon} label={label} value={spent} note="no cap set (Rules page)" />;
  return (
    <Kpi
      icon={WalletIcon}
      label={label}
      value={`${spent} of $${b.cap_usd.toFixed(2)}`}
      level={lower(b.spent_usd / b.cap_usd, 0.8, 1)}
      criterion="under 80% on track, up to 100% watch"
      note={b.reached ? `Spent: questions are answered by the rules at $0 ${after}` : `$${(b.left_usd ?? 0).toFixed(4)} left`}
    />
  );
}

export function MetricsView() {
  const m = useApi<Metrics>("/api/metrics");
  if (m.error) return <ErrorBox error={m.error} />;
  if (!m.data) return <MetricsSkeleton />;
  const d = m.data;
  if (!d.questions)
    return (
      <Section title="No answers yet" icon={ChartColumnIcon}>
        <p className="small muted" style={{ margin: 0 }}>Ask ShelfGuard something first; every answer is measured here.</p>
        <Button variant="primary" size="sm" onClick={() => navigate(sectionPath("ask"))} style={{ justifySelf: "start" }}>Open Ask ShelfGuard</Button>
      </Section>
    );
  return (
    <>
      <div className="report__stats">
        <Kpi icon={ChartColumnIcon} label="Answers" value={num(d.questions)} note={Object.entries(d.by_mode).map(([k, v]) => `${k} ${v}`).join(" · ")} />
        <Kpi icon={ClockIcon} label="Latency p50 / p95" value={`${Math.round(d.latency_ms.p50)} ms`} level={lower(d.latency_ms.p50, 2000, 5000)} criterion="2 s or less on track, 5 s or less watch" note={`p95 ${Math.round(d.latency_ms.p95)} ms · max ${Math.round(d.latency_ms.max)} ms`} />
        <Kpi icon={GaugeIcon} label="Cache hit rate" value={pct(d.cache_hit_rate, 0)} level={higher(d.cache_hit_rate, 0.5, 0.2)} criterion="50% or more on track, 20% or more watch" note="answers and tool results, keyed by data and rules version" />
        <Kpi icon={CpuIcon} label="Model cost" value={`$${d.cost_usd.toFixed(4)}`} note={`${d.model_calls} calls · ${num(d.input_tokens)} in / ${num(d.output_tokens)} out tokens`} />
      </div>
      {d.budget && (
        <div className="report__stats">
          <BudgetKpi label="AI budget today" b={d.budget.day} after="until midnight" />
          <BudgetKpi label="AI budget this month" b={d.budget.month} after="until the month ends" />
        </div>
      )}
      <div className="sg-grid sg-grid--wide">
        <Section title="What the assistant looked up" icon={ScanSearchIcon}>
          <BarChart rows={Object.entries(d.tools).sort((a, b) => b[1] - a[1]).map(([tool, calls]) => ({ tool, calls }))} x="tool" y="calls" label="Calls per tool" />
        </Section>
        <Section title="Safety checks" icon={ShieldCheckIcon}>
          <div className="sg-tiles">
            <Tile v={String(d.refused)} l="questions refused by the guard" />
            <Tile v={String(d.ungrounded)} l="answers with a number no tool returned (replaced)" />
            <Tile v={String(d.guard_events)} l="guard events" />
            <Tile v={Object.entries(d.planners).map(([k, v]) => `${k} ${v}`).join(", ")} l="planner used" />
          </div>
        </Section>
      </div>
      <Section title="Recent answers" icon={ClockIcon}>
        <DataTable label="Recent answers" rows={d.recent} />
      </Section>
    </>
  );
}
