/*
 * Configure: where ShelfGuard reads its data. Opened from ROIzor's rail (Set up › Configure).
 *
 * Upload: a data folder, loose files or a .zip, up to 50 MB. Three bars follow it through: the bytes sent, the schema
 * checks (every one must pass, or nothing runs and the page asks for the corrected files), and the nine blocks of
 * the run that starts on its own once the checks pass, as Run again does.
 *
 * Connectors: a folder or a database, with its properties. Passwords are kept on the desk's computer and never come
 * back to the page. A folder's test is the same schema checks; a database's test is whether it answers.
 */
import { useEffect, useRef, useState, type DragEvent } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { TextField } from "@/components/ui/text-field";
import { Icon } from "@/components/studio/Icon";
import { FileStackIcon, GitMergeIcon, ListChecksIcon, PencilIcon, PlayIcon, PlugIcon, PlusIcon, TrashIcon, UploadIcon } from "@/lib/icons";
import { navigate } from "@/lib/router";
import {
  MAX_UPLOAD_BYTES,
  STEPS,
  api,
  refreshAll,
  running,
  sectionPath,
  stepProgress,
  uploadFiles,
  useApi,
  type Connector,
  type ConnectorKind,
  type ConnectorTest,
  type Connectors,
  type Job,
  type PickedFile,
  type RunConfig,
  type SchemaCheck,
  type UploadResult,
} from "@/lib/shelfguard";
import { DataTable, ErrorBox, Section, StatusIcon } from "./parts";
import { ConnectorsSkeleton } from "./Skeleton";

const mb = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(1)} MB`;

/** Keep data files only; never anything in _key/ or a hidden folder */
function isData(path: string) {
  const parts = path.split("/");
  if (parts.slice(0, -1).some((p) => p.startsWith("_") || p.startsWith("."))) return false;
  return /\.(csv|md|json|zip)$/i.test(parts[parts.length - 1]);
}

/** The files of a drop, folders walked (but not _key/ or hidden ones). The entries are taken before any await:
 *  the browser empties the drop once the handler returns */
async function fromDrop(dt: DataTransfer): Promise<PickedFile[]> {
  const entries = [...dt.items].map((i) => i.webkitGetAsEntry?.()).filter((e): e is FileSystemEntry => !!e);
  if (!entries.length) return [...dt.files].map((file) => ({ file, path: file.name }));
  const out: PickedFile[] = [];
  const walk = async (entry: FileSystemEntry, prefix: string): Promise<void> => {
    if (entry.isFile) {
      const file = await new Promise<File>((res, rej) => (entry as FileSystemFileEntry).file(res, rej));
      out.push({ file, path: prefix + entry.name });
    } else if (entry.isDirectory && !entry.name.startsWith("_") && !entry.name.startsWith(".")) {
      const reader = (entry as FileSystemDirectoryEntry).createReader();
      for (;;) {
        const batch = await new Promise<FileSystemEntry[]>((res, rej) => reader.readEntries(res, rej));
        if (!batch.length) break;
        for (const child of batch) await walk(child, `${prefix}${entry.name}/`);
      }
    }
  };
  for (const e of entries) await walk(e, "");
  return out;
}

/** A labelled bar: the label and its figure on one line, the bar under them */
function Progress({ label, value, max, figure, tone }: { label: string; value: number; max: number; figure: string; tone?: "ok" | "err" }) {
  const pctDone = max ? Math.min(100, Math.round((value / max) * 100)) : 0;
  return (
    <div className="sg-progress" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pctDone}>
      <div className="sg-progress__head small">
        <span>{label}</span>
        <span className="muted">{figure}</span>
      </div>
      <span className="report__bar-track" aria-hidden>
        <span className="report__bar" data-tone={tone} style={{ width: `${pctDone}%` }} />
      </span>
    </div>
  );
}

function CheckList({ checks }: { checks: SchemaCheck[] }) {
  return (
    <ul className="sg-checks" aria-label="Schema checks">
      {checks.map((c) => (
        <li key={c.id} className="sg-checks__row" data-status={c.status}>
          <StatusIcon status={c.status} />
          <span className="sg-checks__title">{c.title}</span>
          <span className="sg-checks__detail small muted">{c.detail}</span>
        </li>
      ))}
    </ul>
  );
}

type Stage = "idle" | "uploading" | "checking" | "failed" | "starting" | "running" | "done" | "error";

export function ConfigureView({ job, onRun }: { job: Job | null; onRun: (over?: Partial<RunConfig>) => Promise<void> }) {
  const conn = useApi<Connectors>("/api/connectors");
  return (
    <>
      <UploadPanel job={job} onRun={onRun} />
      <StandardizePanel job={job} onRun={onRun} />
      {conn.error ? <ErrorBox error={conn.error} /> : !conn.data ? <ConnectorsSkeleton /> : <ConnectorsPanel data={conn.data} reload={conn.reload} job={job} onRun={onRun} />}
    </>
  );
}

type IngestMapping = { target: string; source: string; method: string; score: number; sample_in: string; sample_out: string };
type IngestFile = { file: string; table: string; table_score: number; rows_in: number; rows_out: number; grain: string; mapping: IngestMapping[]; ignored: string[]; missing: string[]; issues: { field: string; count: number; examples: string[]; what: string }[] };
type IngestReport = {
  raw: string;
  out: string;
  files: IngestFile[];
  unrecognised: string[];
  tables: Record<string, { rows: number; from: string[]; daily_rows_rolled_up?: number; weeks_in_two_sources?: number }>;
  missing_tables: string[];
  checks: SchemaCheck[];
  quality: { severity: string; file: string; kind: string; count: number; impact: string }[];
  model: { used: boolean; calls: number; cost_usd: number };
  seconds: number;
};

/** Raw silo exports (ERP, finance, field app, DMS) -> the standard folder: which file is which table,
 * which column is which field and how it was found, what could not be read, and the schema checks. */
function StandardizePanel({ job, onRun }: { job: Job | null; onRun: (over?: Partial<RunConfig>) => Promise<void> }) {
  const last = useApi<IngestReport | Record<string, never>>("/api/ingest/report");
  const [folder, setFolder] = useState("data/silos");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [report, setReport] = useState<IngestReport | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const shown = report ?? (last.data && "files" in last.data ? (last.data as IngestReport) : null);
  const go = async () => {
    setBusy(true);
    setError("");
    try {
      setReport(await api<IngestReport>("/api/ingest", { method: "POST", body: { folder } }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const failed = shown?.checks.filter((c) => c.status === "fail").length ?? 0;
  return (
    <Section title="Standardize raw exports" icon={GitMergeIcon} aside={<span className="small muted">when the data is in silos · rules: ingest.enabled</span>}>
      <p className="small muted" style={{ margin: 0 }}>
        Point at a folder of raw exports: ERP masters, a finance claims export, the field app's visit log, distributors' daily bills.
        Each file is matched to a standard table and each column to a field: by its name, a name other systems use, a close name whose
        values fit, or, only when approved, the model. Dates, money (whole rupees or paise), checkboxes, lists and claim periods are
        converted, daily sales are rolled up to weeks, and the schema checks and data-quality scan run on the result.
      </p>
      <div style={{ display: "flex", gap: 12, alignItems: "end", flexWrap: "wrap" }}>
        <div style={{ minWidth: 320, flex: 1 }}>
          <TextField label="Raw exports folder" value={folder} onChange={(e) => setFolder(e.target.value)} hint="make silos writes data/silos from data/out" />
        </div>
        <Button variant="secondary" icon={<Icon icon={GitMergeIcon} />} loading={busy} disabled={busy || running(job)} onClick={go}>
          Standardize
        </Button>
        <Button
          variant="primary"
          icon={<Icon icon={PlayIcon} />}
          disabled={busy || running(job) || !shown || failed > 0}
          onClick={() => onRun({ source: "raw", folder, force: true }).catch((e: Error) => setError(e.message))}
        >
          Standardize and run
        </Button>
      </div>
      {error && <ErrorBox error={error} />}
      {shown && (
        <div style={{ display: "grid", gap: 12 }}>
          <div className="sg-chips">
            <Badge tone={failed ? "danger" : "success"} dot>{failed ? `${failed} schema checks fail` : `All ${shown.checks.length} schema checks pass`}</Badge>
            <Badge tone="neutral">{`${shown.files.length} files read · ${shown.seconds}s`}</Badge>
            {shown.tables["sales_weekly.csv"]?.daily_rows_rolled_up ? <Badge tone="info">{`${shown.tables["sales_weekly.csv"].daily_rows_rolled_up.toLocaleString()} daily rows rolled up to weeks`}</Badge> : null}
            {shown.unrecognised.length > 0 && <Badge tone="warning">{`Not recognised: ${shown.unrecognised.join(", ")}`}</Badge>}
            {shown.missing_tables.length > 0 && <Badge tone="warning">{`No file for: ${shown.missing_tables.join(", ")}`}</Badge>}
            <Badge tone="neutral">{shown.model.used ? `Model: ${shown.model.calls} calls, $${shown.model.cost_usd.toFixed(4)}` : "No model used"}</Badge>
            <span className="small muted">{`${shown.raw} -> ${shown.out}`}</span>
          </div>
          <DataTable
            flat
            label="What each file became"
            rows={shown.files.map((f) => ({ ...f, fields: `${f.mapping.length} mapped${f.missing.length ? `, missing ${f.missing.join(", ")}` : ""}`, problems: f.issues.reduce((n, i) => n + i.count, 0) }))}
            rowKey={(r) => r.file}
            selected={open}
            onRow={(r) => setOpen(open === r.file ? null : r.file)}
            columns={[
              { key: "file", label: "Raw file", render: (r) => <span className="mono small">{r.file}</span> },
              { key: "table", label: "Standard table" },
              { key: "grain", label: "Grain" },
              { key: "rows_in", label: "Rows in", num: true },
              { key: "rows_out", label: "Rows out", num: true },
              { key: "fields", label: "Fields" },
              { key: "problems", label: "Unreadable values", num: true },
            ]}
          />
          {shown.files
            .filter((f) => f.file === open)
            .map((f) => (
              <div key={f.file} style={{ display: "grid", gap: 8 }}>
                <b className="small">{`${f.file}: column by column`}</b>
                <DataTable
                  flat
                  label="Field mapping"
                  rows={f.mapping}
                  rowKey={(m) => m.target}
                  columns={[
                    { key: "target", label: "Standard field" },
                    { key: "source", label: "Raw column", render: (m) => <span className="mono small">{m.source}</span> },
                    { key: "method", label: "Found by", render: (m) => <Badge tone={m.method === "model" ? "purple" : m.method === "similar" ? "info" : "neutral"}>{m.method}</Badge> },
                    { key: "score", label: "Sure", num: true, render: (m) => m.score.toFixed(2) },
                    { key: "sample_in", label: "Raw value", render: (m) => <span className="mono small">{m.sample_in}</span> },
                    { key: "sample_out", label: "Standard value", render: (m) => <span className="mono small">{m.sample_out}</span> },
                  ]}
                />
                {f.ignored.length > 0 && <p className="small muted" style={{ margin: 0 }}>{`Not used: ${f.ignored.join(", ")}`}</p>}
                {f.issues.map((i) => (
                  <p key={i.field} className="small sev-warn" style={{ margin: 0 }}>{`${i.field}: ${i.what} (${i.examples.join(", ")})`}</p>
                ))}
              </div>
            ))}
          {shown.quality.length > 0 && (
            <DataTable
              flat
              label="Data quality on the standardized data"
              rows={shown.quality}
              rowKey={(q) => `${q.file}-${q.kind}`}
              columns={[
                { key: "severity", label: "Severity", render: (q) => <span className={`sev-${q.severity}`}>{q.severity}</span> },
                { key: "file", label: "File" },
                { key: "kind", label: "Issue" },
                { key: "count", label: "Count", num: true },
                { key: "impact", label: "Impact", render: (q) => <span className="small">{q.impact}</span> },
              ]}
            />
          )}
        </div>
      )}
    </Section>
  );
}

function UploadPanel({ job, onRun }: { job: Job | null; onRun: (over?: Partial<RunConfig>) => Promise<void> }) {
  const [picked, setPicked] = useState<PickedFile[]>([]);
  const [skipped, setSkipped] = useState(0);
  const [stage, setStage] = useState<Stage>("idle");
  const [sent, setSent] = useState({ loaded: 0, total: 0 });
  const [result, setResult] = useState<UploadResult | null>(null);
  const [error, setError] = useState("");
  const [over, setOver] = useState(false);
  const filesRef = useRef<HTMLInputElement>(null);
  const folderRef = useRef<HTMLInputElement>(null);

  const total = picked.reduce((s, p) => s + p.file.size, 0);
  const tooBig = total > MAX_UPLOAD_BYTES;
  const busy = stage === "uploading" || stage === "checking" || stage === "starting" || stage === "running";

  // The run this upload started: follow it to the end, then every page reads the new data
  const progress = stepProgress(job?.log ?? []);
  const blocksDone = Object.keys(progress).length;
  useEffect(() => {
    if (stage !== "running" || !job) return;
    if (job.state === "done") setStage("done");
    else if (job.state === "error" || job.state === "failed") {
      setError(job.error || "The run stopped.");
      setStage("error");
    }
  }, [stage, job]);

  const choose = (list: PickedFile[]) => {
    const keep = list.filter((p) => isData(p.path));
    setPicked(keep);
    setSkipped(list.length - keep.length);
    setResult(null);
    setError("");
    setStage("idle");
  };

  const start = async () => {
    if (!picked.length || tooBig) return;
    setError("");
    setResult(null);
    setStage("uploading");
    setSent({ loaded: 0, total });
    try {
      const r = await uploadFiles(picked, (loaded, all) => {
        setSent({ loaded, total: all });
        if (loaded >= all) setStage("checking");
      });
      setResult(r);
      if (!r.ok || !r.folder) {
        setStage("failed");
        return;
      }
      // "running" only once the new run has started, so the last run's "done" is not taken for this one's
      setStage("starting");
      await onRun({ source: "folder", folder: r.folder, force: true });
      setStage("running");
    } catch (e) {
      setError((e as Error).message);
      setStage("error");
    }
  };

  const onDrop = async (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setOver(false);
    if (busy) return;
    choose(await fromDrop(e.dataTransfer));
  };

  const checks = result?.checks ?? [];
  const passed = checks.filter((c) => c.status === "pass").length;
  const csvs = picked.filter((p) => /\.csv$/i.test(p.path)).length;
  const docs = picked.filter((p) => /\.md$/i.test(p.path)).length;
  const zips = picked.filter((p) => /\.zip$/i.test(p.path)).length;

  return (
    <Section title="Upload data" icon={UploadIcon} aside={<span className="small muted">up to 50 MB · a data folder, its files, or a .zip</span>}>
      <div
        className="sg-drop"
        data-over={over || undefined}
        data-disabled={busy || undefined}
        onDragOver={(e) => {
          e.preventDefault();
          if (!busy) setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        <Icon icon={FileStackIcon} size={22} />
        <p style={{ margin: 0 }}>
          <strong>Drop the data folder here</strong>
          <span className="muted">, or choose it</span>
        </p>
        <p className="small muted" style={{ margin: 0 }}>
          deductions, visits, sales_weekly, stores, retailers and products as CSV, the agreements/ folder of .md files, and meta.json. An answer key (_key/) is never sent.
        </p>
        <div className="label-row">
          <Button variant="secondary" size="sm" disabled={busy} onClick={() => folderRef.current?.click()}>Choose folder</Button>
          <Button variant="ghost" size="sm" disabled={busy} onClick={() => filesRef.current?.click()}>Choose files</Button>
        </div>
        <input
          ref={(el) => {
            folderRef.current = el;
            el?.setAttribute("webkitdirectory", "");
          }}
          type="file"
          multiple
          hidden
          onChange={(e) => (choose([...(e.target.files ?? [])].map((file) => ({ file, path: file.webkitRelativePath || file.name }))), (e.target.value = ""))}
        />
        <input
          ref={filesRef}
          type="file"
          multiple
          hidden
          accept=".csv,.md,.json,.zip"
          onChange={(e) => (choose([...(e.target.files ?? [])].map((file) => ({ file, path: file.name }))), (e.target.value = ""))}
        />
      </div>

      {picked.length > 0 && (
        <div className="sg-upload__chosen">
          <span className="small">
            <strong>{`${picked.length} files · ${mb(total)}`}</strong>
            <span className="muted">{` · ${csvs} CSV, ${docs} agreement files${zips ? `, ${zips} .zip` : ""}${skipped ? ` · ${skipped} skipped (not data, or an answer key)` : ""}`}</span>
          </span>
          {tooBig && <span className="small sev-error">{`${mb(total)} is over the 50 MB limit: upload fewer files.`}</span>}
          <span className="label-row">
            <Button variant="primary" size="sm" icon={<Icon icon={UploadIcon} />} disabled={busy || tooBig} loading={stage === "uploading" || stage === "checking"} onClick={start}>
              Upload and check
            </Button>
            <Button variant="ghost" size="sm" disabled={busy} onClick={() => choose([])}>Clear</Button>
          </span>
        </div>
      )}

      {stage !== "idle" && (
        <ol className="sg-upload__stages" aria-label="Upload progress">
          <li>
            <Progress label="1 · Upload" value={sent.loaded} max={sent.total || 1} figure={`${mb(sent.loaded)} of ${mb(sent.total)}`} />
          </li>
          <li>
            {stage === "uploading" ? (
              <Progress label="2 · Schema checks" value={0} max={1} figure="after the upload" />
            ) : stage === "checking" ? (
              <Progress label="2 · Schema checks" value={0} max={1} figure="checking every file…" />
            ) : stage === "error" && !checks.length ? (
              <Progress label="2 · Schema checks" value={0} max={1} figure="not reached" />
            ) : checks.length ? (
              <Progress label="2 · Schema checks" value={passed} max={checks.length} figure={`${passed} of ${checks.length} pass`} tone={passed === checks.length ? "ok" : "err"} />
            ) : (
              <Progress label="2 · Schema checks" value={0} max={1} figure="not reached" />
            )}
          </li>
          <li>
            <Progress
              label="3 · Run the nine blocks"
              value={stage === "done" ? 9 : stage === "running" ? blocksDone : 0}
              max={9}
              figure={stage === "done" ? "done" : stage === "starting" ? "starting…" : stage === "running" ? `${Math.min(blocksDone + 1, 9)} of 9 · ${STEPS[Math.min(blocksDone, 8)].name}` : stage === "failed" ? "not run" : "after every check passes"}
              tone={stage === "done" ? "ok" : undefined}
            />
          </li>
        </ol>
      )}

      {error && <ErrorBox error={error} />}
      {stage === "failed" && (
        <div className="sg-error" role="alert">
          {`${checks.length - passed} of ${checks.length} checks failed, so nothing was run and the upload was not kept. Fix the files below and upload the corrected data.`}
        </div>
      )}
      {stage === "done" && result && (
        <div className="sg-done" role="status">
          <p style={{ margin: 0 }}>
            <strong>{`Done: every page now shows ${result.name}.`}</strong>
            {" No answer key came with it, so the run is not scored."}
          </p>
          <span className="label-row">
            <Button variant="secondary" size="sm" onClick={() => navigate(sectionPath("overview"))}>Open the Overview</Button>
            <Button variant="ghost" size="sm" onClick={() => navigate(sectionPath("kpis"))}>Open the KPIs</Button>
          </span>
        </div>
      )}
      {checks.length > 0 && <CheckList checks={checks} />}
      {result && result.skipped.length > 0 && (
        <p className="small muted" style={{ margin: 0 }}>{`Skipped: ${result.skipped.slice(0, 6).map((s) => `${s.name} (${s.why})`).join(", ")}${result.skipped.length > 6 ? " …" : ""}`}</p>
      )}
    </Section>
  );
}

/* ---------- Connectors ---------- */

type Draft = { id?: string; kind: string; name: string; properties: Record<string, string | number | boolean>; secrets_set: string[] };

const summary = (c: Connector) => {
  const p = c.properties;
  if (c.kind === "folder") return String(p.path ?? "");
  if (c.kind === "snowflake") return `${p.account} · ${p.database}.${p.schema}`;
  if (c.kind === "bigquery") return `${p.project}.${p.dataset}`;
  if (c.kind === "s3") return `s3://${p.bucket}/${p.prefix ?? ""}`;
  return `${p.host}:${p.port} · ${p.database}`;
};

function blank(kind: string, spec: ConnectorKind): Draft {
  return { kind, name: "", secrets_set: [], properties: Object.fromEntries(spec.properties.map((p) => [p.key, p.default ?? (p.type === "switch" ? false : "")])) };
}

function ConnectorsPanel({ data, reload, job, onRun }: { data: Connectors; reload: () => void; job: Job | null; onRun: (over?: Partial<RunConfig>) => Promise<void> }) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [tests, setTests] = useState<Record<string, ConnectorTest | "testing">>({});
  const [error, setError] = useState("");
  const kinds = Object.entries(data.kinds);
  const busy = running(job);

  const test = async (key: string, body: { id?: string; kind: string; properties: Draft["properties"] }) => {
    setTests((t) => ({ ...t, [key]: "testing" }));
    try {
      const r = await api<ConnectorTest>("/api/connectors/test", { method: "POST", body });
      setTests((t) => ({ ...t, [key]: r }));
    } catch (e) {
      setTests((t) => ({ ...t, [key]: { ok: false, detail: (e as Error).message } }));
    }
  };
  const remove = async (c: Connector) => {
    if (!window.confirm(`Delete the connector "${c.name}"? Its saved properties and password go with it.`)) return;
    try {
      await api("/api/connectors/delete", { method: "POST", body: { id: c.id } });
      reload();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const [started, setStarted] = useState<string | null>(null);
  /** A folder runs as it is; a database or bucket is read into a folder first, checked, then run */
  const use = async (c: Connector) => {
    setError("");
    try {
      await onRun({ source: "connector", connector_id: c.id, force: true });
      setStarted(c.id);
      refreshAll();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const lastLine = job?.log?.[job.log.length - 1] ?? "";

  return (
    <Section
      title="Connectors"
      icon={PlugIcon}
      aside={
        !draft && (
          <Button variant="secondary" size="sm" icon={<Icon icon={PlusIcon} />} onClick={() => setDraft(blank("postgres", data.kinds.postgres))}>
            Add a connector
          </Button>
        )
      }
    >
      <p className="small muted" style={{ margin: 0 }}>
        Run on a connector and the run reads it first: a database's tables (named as the files, plus agreements and meta) into a folder under data/imports/, checked as an upload is checked, then the nine blocks. Test connects and counts each table's rows. Passwords stay on this computer (runs/connectors.json, never committed) and never come back to this page.
      </p>
      {error && <ErrorBox error={error} />}
      {draft && (
        <ConnectorForm
          draft={draft}
          kinds={data.kinds}
          onChange={setDraft}
          onCancel={() => setDraft(null)}
          onSaved={() => {
            setDraft(null);
            reload();
          }}
          onTest={(d) => test("draft", { id: d.id, kind: d.kind, properties: d.properties })}
          result={tests.draft}
        />
      )}
      {data.connectors.length === 0 && !draft ? (
        <p className="muted small sg-none">No connectors yet. Add one for a folder of exports or a database.</p>
      ) : (
        <ul className="sg-connectors">
          {data.connectors.map((c) => {
            const t = tests[c.id];
            const done = t && t !== "testing" ? t : null;
            return (
              <li key={c.id} className="sg-connectors__row">
                <div className="sg-connectors__main">
                  <span className="label-row">
                    <strong>{c.name}</strong>
                    <Badge tone="neutral">{data.kinds[c.kind]?.label ?? c.kind}</Badge>
                    {c.secrets_set.length > 0 && <Badge tone="neutral">password set</Badge>}
                    {done && <Badge tone={done.ok ? "success" : "danger"} dot>{done.ok ? "passed" : "failed"}</Badge>}
                  </span>
                  <span className="small muted">{summary(c)}</span>
                  {done && <span className="small">{done.detail}</span>}
                  {started === c.id && (busy ? <span className="small muted" aria-live="polite">{lastLine}</span> : job?.state === "error" ? <span className="small sev-error">{job.error}</span> : job?.state === "done" ? <span className="small">Run finished: every page now shows what it read.</span> : null)}
                  {done?.checks && <CheckList checks={done.ok ? done.checks : done.checks.filter((x) => x.status === "fail")} />}
                </div>
                <span className="label-row">
                  <Button variant="secondary" size="sm" icon={<Icon icon={ListChecksIcon} />} loading={t === "testing"} onClick={() => test(c.id, { id: c.id, kind: c.kind, properties: c.properties })}>
                    Test
                  </Button>
                  <Button variant="primary" size="sm" icon={<Icon icon={PlayIcon} />} disabled={busy} loading={busy && started === c.id} onClick={() => use(c)} title="Read it, check it against the schema, then run the nine blocks on it">
                    Run on it
                  </Button>
                  <Button variant="ghost" size="sm" icon={<Icon icon={PencilIcon} />} onClick={() => setDraft({ ...c, properties: { ...c.properties } })}>
                    Edit
                  </Button>
                  <IconButton variant="ghost" size="sm" icon={TrashIcon} label={`Delete ${c.name}`} onClick={() => remove(c)} />
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {kinds.length === 0 && <p className="small muted">The desk offers no connector kinds.</p>}
    </Section>
  );
}

function ConnectorForm({ draft, kinds, onChange, onCancel, onSaved, onTest, result }: {
  draft: Draft;
  kinds: Record<string, ConnectorKind>;
  onChange: (d: Draft) => void;
  onCancel: () => void;
  onSaved: () => void;
  onTest: (d: Draft) => void;
  result?: ConnectorTest | "testing";
}) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const spec = kinds[draft.kind];
  const set = (key: string, value: string | number | boolean) => onChange({ ...draft, properties: { ...draft.properties, [key]: value } });
  const save = async () => {
    setSaving(true);
    setError("");
    try {
      await api("/api/connectors/save", { method: "POST", body: draft });
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };
  const done = result && result !== "testing" ? result : null;
  return (
    <div className="sg-connector-form">
      <div className="sg-form">
        <Select
          label="Kind"
          value={draft.kind}
          disabled={!!draft.id}
          onChange={(v) => onChange({ ...blank(v, kinds[v]), name: draft.name })}
          options={Object.entries(kinds).map(([value, k]) => ({ value, label: k.label, description: k.description }))}
        />
        <TextField label="Name" value={draft.name} onChange={(e) => onChange({ ...draft, name: e.target.value })} placeholder="Finance warehouse" maxLength={60} />
        <p className="sg-form__full small muted" style={{ margin: 0 }}>{spec.description}</p>
        {spec.properties.map((p) => {
          const v = draft.properties[p.key];
          if (p.type === "switch") return <Switch key={p.key} label={p.label} checked={!!v} onChange={(e) => set(p.key, e.target.checked)} />;
          if (p.type === "select")
            return <Select key={p.key} label={p.label} value={String(v ?? "")} onChange={(x) => set(p.key, x)} options={(p.options ?? []).map((o) => ({ value: o, label: o }))} />;
          const secretSet = p.type === "secret" && draft.secrets_set.includes(p.key);
          return (
            <TextField
              key={p.key}
              label={p.label}
              type={p.type === "secret" ? "password" : p.type === "number" ? "number" : "text"}
              value={String(v ?? "")}
              onChange={(e) => set(p.key, p.type === "number" ? e.target.value.replace(/\D/g, "") : e.target.value)}
              optional={!p.required}
              autoComplete={p.type === "secret" ? "new-password" : "off"}
              placeholder={secretSet ? "Saved: leave empty to keep it" : p.default !== undefined ? String(p.default) : undefined}
              hint={p.hint}
            />
          );
        })}
        <div className="sg-form__full sg-form__actions">
          <Button variant="primary" loading={saving} onClick={save}>{draft.id ? "Save changes" : "Save the connector"}</Button>
          <Button variant="secondary" icon={<Icon icon={ListChecksIcon} />} loading={result === "testing"} onClick={() => onTest(draft)}>Test</Button>
          <Button variant="ghost" onClick={onCancel}>Cancel</Button>
          {error && <span className="small sev-error">{error}</span>}
        </div>
        {done && (
          <div className="sg-form__full">
            <p className={`small ${done.ok ? "" : "sev-error"}`} style={{ margin: 0 }}>
              <StatusIcon status={done.ok ? "pass" : "fail"} /> {done.detail}
            </p>
            {done.checks && <CheckList checks={done.checks} />}
          </div>
        )}
      </div>
    </div>
  );
}
