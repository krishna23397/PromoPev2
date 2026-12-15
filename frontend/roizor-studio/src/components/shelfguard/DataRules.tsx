/*
 * Data quality and Rules.
 * - Data quality: issues per file, worst first, with what each would do in the real world; the gate, and a run with
 *   or without it. With the gate on, a line that rests on an error goes to Review data instead of being filed.
 * - Rules: first the statement's seven finding rules, fixed and read-only, in the order they are checked; then every
 *   setting in usecase/rules.yaml, grouped as the file groups them. Each value can be changed in place; the server
 *   validates it, writes the file, and the next run uses it.
 */
import { useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { TextField } from "@/components/ui/text-field";
import { Badge } from "@/components/ui/badge";
import { Icon } from "@/components/studio/Icon";
import { DatabaseZapIcon, FileTextIcon, ListChecksIcon, PlayIcon, SlidersHorizontalIcon, ShieldAlertIcon } from "@/lib/icons";
import { FINDING_RULES, api, humanize, refreshAll, useApi, type Quality, type QualityIssue, type Rules } from "@/lib/shelfguard";
import { Bars, DataTable, ErrorBox, Kpi, Section } from "./parts";
import { QualitySkeleton, RulesSkeleton } from "./Skeleton";

const FILES = ["agreements", "visits.csv", "sales_weekly.csv", "deductions.csv"];
const fileOf = (i: QualityIssue) => i.file.split("/")[0];

export function QualityView({ onRun, busy }: { onRun: (gate: boolean) => void; busy: boolean }) {
  const q = useApi<Quality>("/api/quality");
  const [sev, setSev] = useState("");
  const [file, setFile] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");
  const issues = q.data?.issues ?? [];
  const shown = useMemo(() => issues.filter((i) => (!sev || i.severity === sev) && (!file || fileOf(i) === file)), [issues, sev, file]);
  if (q.error) return <ErrorBox error={q.error} />;
  if (!q.data) return <QualitySkeleton />;
  const gateOn = q.data.gate === "on";
  const per = (f: string, s?: string) => issues.filter((i) => fileOf(i) === f && (!s || i.severity === s)).length;
  const errors = issues.filter((i) => i.severity === "error").length;

  const setGate = async (on: boolean) => {
    setSaving(true);
    setErr("");
    try {
      await api<Rules>("/api/rules", { method: "POST", body: { key: "data_quality.gate", value: on } });
      refreshAll();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <Section
        title="The data-quality gate"
        icon={ShieldAlertIcon}
        aside={<Badge tone={gateOn ? "warning" : "neutral"} dot>{gateOn ? "On: bad data is held" : "Off: every row is allowed"}</Badge>}
      >
        <p className="small" style={{ margin: 0, lineHeight: 1.55 }}>{q.data.note}</p>
        <div className="sg-form__actions">
          <Switch label="Hold lines that rest on an error (data_quality.gate)" checked={gateOn} disabled={saving} onChange={(e) => setGate(e.target.checked)} />
          <span className="sg-grow" />
          <Button variant="secondary" size="sm" icon={<Icon icon={PlayIcon} />} disabled={busy} onClick={() => onRun(false)}>Run without the gate</Button>
          <Button variant="primary" size="sm" icon={<Icon icon={PlayIcon} />} disabled={busy} onClick={() => onRun(true)}>Run with the gate</Button>
        </div>
        {err && <ErrorBox error={err} />}
      </Section>

      <div className="report__stats">
        {FILES.map((f) => (
          <Kpi
            key={f}
            icon={FileTextIcon}
            label={f}
            value={per(f)}
            active={file === f}
            onClick={() => setFile(file === f ? "" : f)}
            note={
              <span>
                <span className="sev-error">{per(f, "error")} errors</span> · <span className="sev-warn">{per(f, "warn")} warnings</span> · {per(f, "info")} notes
              </span>
            }
          />
        ))}
      </div>

      <div className="sg-grid sg-grid--wide">
        <Section title="Data issues by type, most serious first" icon={DatabaseZapIcon} aside={<span className="small muted">{`${issues.length} issues, ${errors} errors`}</span>}>
          <DataTable
            label="Issues by kind"
            rows={q.data.summary}
            rowKey={(r) => `${r.file}-${r.kind}`}
            columns={[
              { key: "severity", label: "Severity", render: (r) => <span className={`sev-${r.severity}`}>{r.severity}</span> },
              { key: "file", label: "File" },
              { key: "kind", label: "Issue", render: (r) => humanize(r.kind) },
              { key: "count", label: "Count", num: true },
              { key: "impact", label: "What it would do", render: (r) => <span className="small">{r.impact}</span> },
            ]}
          />
        </Section>
        <Section title="Errors in each data file" icon={FileTextIcon} aside={<span className="small muted">errors · of all issues in the file</span>}>
          <Bars label="Errors per file" items={FILES.map((f) => ({ label: f, value: per(f, "error"), tone: "err" as const, display: `${per(f, "error")} of ${per(f)}` }))} />
          <p className="small muted" style={{ margin: 0 }}>
            Errors can make a dispute wrong and are held when the gate is on. Warnings only touch the sales signals. Notes (a rep's note against the checkbox) are handled by the rules: the note wins.
          </p>
        </Section>
      </div>

      <Section
        title="Every issue, with its file and line"
        icon={FileTextIcon}
        aside={
          <SegmentedControl
            size="sm"
            aria-label="Severity"
            value={sev}
            onChange={setSev}
            options={[
              { value: "", label: "All" },
              { value: "error", label: "Errors" },
              { value: "warn", label: "Warnings" },
              { value: "info", label: "Notes" },
            ]}
          />
        }
      >
        <DataTable
          label="Every issue"
          rows={shown}
          rowKey={(r) => `${r.file}-${r.line}-${r.kind}-${r.id}`}
          limit={400}
          columns={[
            { key: "severity", label: "Severity", render: (r) => <span className={`sev-${r.severity}`}>{r.severity}</span> },
            { key: "file", label: "File", render: (r) => <span className="mono small">{r.file}</span> },
            { key: "line", label: "Line", num: true },
            { key: "id", label: "Record", render: (r) => <span className="mono small">{r.id}</span> },
            { key: "kind", label: "Issue", render: (r) => humanize(r.kind) },
            { key: "detail", label: "Detail", render: (r) => <span className="small">{r.detail}</span> },
          ]}
        />
      </Section>
    </>
  );
}

/* ---------- Rules ---------- */

const CHOICES: Record<string, string[]> = {
  "matching.method": ["normalized", "literal", "fuzzy", "llm", "cascade"],
};
const HINTS: Record<string, string> = {
  auto_file_limit_inr: "Empty uses the data's own limit (₹2,00,000).",
  "matching.method": "normalized is the tested best; llm and cascade need a model in .env.",
  "matching.guard_references": "Strip sentences in a note that try to steer the match.",
  "findings.coverage_min": "Rule 5, insufficient evidence: share of the agreement's stores that must be visited that month (1/2).",
  "findings.mechanic_majority": "Rule 6, below compliance: a store complies when more than this share of its visits show the mechanic.",
  "findings.out_of_stock_max": "Rule 6, below compliance: and no more than this share of its visits show out_of_stock.",
  "data_quality.gate": "On: a line resting on an error goes to Review data, not filed.",
  "agent.case_cap": "At most this many lines get an agent's brief per run.",
  "chat.cache_answers": "Answer a repeated question from the cache.",
};

export function RulesView() {
  const r = useApi<Rules>("/api/rules");
  if (r.error) return <ErrorBox error={r.error} />;
  if (!r.data) return <RulesSkeleton />;
  const rules = r.data.rules;
  const top = Object.entries(rules).filter(([, v]) => typeof v !== "object" || v === null || Array.isArray(v));
  const groups = Object.entries(rules).filter(([, v]) => v && typeof v === "object" && !Array.isArray(v)) as [string, Record<string, unknown>][];
  return (
    <>
      <div className="view__note small">
        <Badge tone="purple">{`version ${r.data.version}`}</Badge>
        Each change is checked, written to usecase/rules.yaml and used by the next run. The same rules can be changed from Inspect ShelfGuard, e.g. "set data_quality.gate true".
      </div>
      <FindingRules />
      {top.length > 0 && (
        <Section title="General settings" icon={SlidersHorizontalIcon}>
          {top.map(([k, v]) => (
            <RuleRow key={k} path={k} value={v} />
          ))}
        </Section>
      )}
      <div className="sg-grid sg-grid--2">
        {groups.map(([g, values]) => (
          <Section key={g} title={humanize(g)} icon={SlidersHorizontalIcon}>
            <div>
              {Object.entries(values).map(([k, v]) => (
                <RuleRow key={k} path={`${g}.${k}`} value={v} />
              ))}
            </div>
          </Section>
        ))}
      </div>
    </>
  );
}

/** The statement's finding rules: checked in this order, the first that applies decides; none applies, it is valid */
function FindingRules() {
  const rows = FINDING_RULES.map((r, i) => ({ n: r.key === "valid" ? "" : String(i + 1), ...r }));
  return (
    <Section title="The finding rules, in the order they are checked" icon={ListChecksIcon} aside={<span className="small muted">fixed by the problem statement</span>}>
      <DataTable
        label="The finding rules"
        rows={rows}
        rowKey={(r) => r.key}
        columns={[
          { key: "n", label: "Rule" },
          { key: "label", label: "Finding", render: (r) => <b>{r.label}</b> },
          { key: "finding", label: "Outcome" },
          { key: "rule", label: "When it applies", render: (r) => <span className="small">{r.rule.replace(/^Rule \d+: /, "")}</span> },
        ]}
      />
      <p className="small muted" style={{ margin: "10px 0 0" }}>
        Compliance is measured per deduction month, on visits to the agreement's stores. A store complies only if more than half its visits show the agreed mechanic and no more than half show out_of_stock. A rep's note can turn a ticked box into "not there", never the reverse. Sales lift is supporting evidence only. A dispute is filed automatically only when the finding is invalid or partial and the disputable amount is at most ₹2,00,000; everything else goes to the analyst.
      </p>
    </Section>
  );
}

function RuleRow({ path, value }: { path: string; value: unknown }) {
  const shown = Array.isArray(value) ? value.join(", ") : value == null ? "" : String(value);
  const [draft, setDraft] = useState(shown);
  const [state, setState] = useState<{ saving: boolean; error: string; saved: boolean }>({ saving: false, error: "", saved: false });
  const save = async (v: unknown) => {
    setState({ saving: true, error: "", saved: false });
    try {
      await api<Rules>("/api/rules", { method: "POST", body: { key: path, value: v } });
      setState({ saving: false, error: "", saved: true });
      refreshAll();
    } catch (e) {
      setState({ saving: false, error: (e as Error).message, saved: false });
    }
  };
  const key = path.split(".").pop() ?? path;
  let control;
  if (typeof value === "boolean") {
    control = <Switch aria-label={path} checked={value} disabled={state.saving} onChange={(e) => save(e.target.checked)} />;
  } else if (CHOICES[path]) {
    control = <Select size="sm" aria-label={path} options={CHOICES[path].map((c) => ({ value: c, label: c }))} value={String(value)} onChange={(v) => save(v)} />;
  } else {
    const dirty = draft !== shown;
    // An emptied box means "not set" (null), never 0: an empty auto-file limit falls back to the data's own limit
    const send = () => save(Array.isArray(value) ? draft.split(",").map((x) => x.trim()).filter(Boolean) : draft.trim() === "" ? null : typeof value === "number" ? Number(draft) : draft);
    control = (
      <span style={{ display: "flex", gap: 6, alignItems: "center" }}>
        <TextField size="sm" aria-label={path} value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => e.key === "Enter" && dirty && send()} placeholder={value == null ? "not set" : undefined} />
        {dirty && <Button size="sm" variant="primary" loading={state.saving} onClick={send}>Save</Button>}
      </span>
    );
  }
  return (
    <div className="sg-rule">
      <span>
        <span className="sg-rule__key">{humanize(key)}</span>
        <span className="small muted mono" style={{ display: "block" }}>{path}</span>
      </span>
      <span className="sg-rule__value">
        {control}
        {HINTS[path] && <span className="small muted" style={{ display: "block", marginTop: 4 }}>{HINTS[path]}</span>}
        {state.error && <span className="small sev-error" style={{ display: "block", marginTop: 4 }}>{state.error}</span>}
      </span>
      <span className="small muted">{state.saved ? "saved" : ""}</span>
    </div>
  );
}

