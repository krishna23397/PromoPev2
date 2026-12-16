/*
 * Deductions: one view for All deductions, the Analyst queue, Review data and Disputes – a full-width filtered table,
 * and the line pressed opens in a side panel from the right (the list stays put, the panel swaps in place). The line shows its story, where it went and why, each rule check with the numbers
 * behind it, the analyst brief, data-quality and sales flags, the deal's terms after amendments, and the visits.
 */
import { useCallback, useMemo, useState, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { TextField } from "@/components/ui/text-field";
import { EmptyState } from "@/components/ui/empty-state";
import { Icon } from "@/components/studio/Icon";
import { AlertIcon, CheckIcon, ClipboardListIcon, DatabaseZapIcon, PlayIcon, ReceiptIcon, SearchIcon, SparklesIcon, TrendingUpIcon } from "@/lib/icons";
import { readJob, startPipeline } from "@/lib/pipeline";
import { useSession } from "@/lib/session";
import { navigate } from "@/lib/router";
import {
  inr,
  inrShort,
  num,
  findingHint,
  findingLabel,
  sectionPath,
  useApi,
  humanize,
  api,
  refreshAll,
  running,
  type CaseGroup,
  type DataIssue,
  type DeductionDetail as Detail,
  type DeductionRow,
  type Overview,
  type SectionId,
} from "@/lib/shelfguard";
import { CountUp, DataTable, ErrorBox, RouteBadge, StatusIcon } from "./parts";
import { SidePanel, neighbours } from "./SidePanel";
import { monthName } from "@/lib/scope";
import { SkDetail, SkTable, Skeleton } from "./Skeleton";

const ROUTE_FOR: Partial<Record<SectionId, string>> = { analyst: "analyst", "review-data": "review_data", disputes: "auto_filed" };

export function DeductionsView({ section, id, overview, retailers }: { section: SectionId; id: string | null; overview: Overview | null; retailers: Record<string, string> }) {
  const fixedRoute = ROUTE_FOR[section] ?? "";
  const [q, setQ] = useState(() => new URLSearchParams(window.location.search).get("q") ?? "");
  const [route, setRoute] = useState("");
  const [caseKey, setCaseKey] = useState(() => new URLSearchParams(window.location.search).get("case") ?? "");
  const params = new URLSearchParams();
  if (fixedRoute || route) params.set("route", fixedRoute || route);
  if (caseKey) params.set("case", caseKey);
  if (q.trim()) params.set("q", q.trim());
  const list = useApi<DeductionRow[]>(`/api/deductions?${params}`);
  const rows = useMemo(() => list.data ?? [], [list.data]);
  const caseOptions = useMemo(() => caseOptionsOf(overview?.cases ?? []), [overview]);
  // A press on a line opens it in the side panel; the list stays where it is, full width
  const open = (lineId: string) => navigate(`${sectionPath(section, lineId)}${window.location.search}`);
  const close = useCallback(() => navigate(`${sectionPath(section)}${window.location.search}`), [section]);
  const near = neighbours(rows, (r) => r.deduction_id, id);

  // The lines in view, in figures: they follow the search and the filters
  const fig = useMemo(() => {
    const f = { taken: 0, disputed: 0, filed: 0, person: 0, personInr: 0, earned: 0, earnedLines: 0 };
    for (const r of rows) {
      f.taken += r.amount;
      if (r.route === "auto_filed") (f.disputed += r.disputable_amount), (f.filed += 1);
      if (r.route === "analyst" || r.route === "review_data") (f.person += 1), (f.personInr += r.amount);
      if (r.route === "none") (f.earned += r.amount), (f.earnedLines += 1);
    }
    return f;
  }, [rows]);

  return (
    <div className="sg-deductions">
      <div className="sg-strip" role="group" aria-label="The lines in view, in figures">
        <Stat label="Lines" value={num(rows.length)} note={!list.data ? "loading…" : rows.length === overview?.deductions ? "every line" : `of ${num(overview?.deductions ?? 0)}`} />
        <Stat label="Taken by retailers" value={inrShort(fig.taken)} note={inr(fig.taken)} />
        <Stat label="Disputed" tone="err" value={inrShort(fig.disputed)} note={`${num(fig.filed)} lines filed with evidence`} />
        <Stat label="With a person" tone="gold" value={num(fig.person)} note={`${inrShort(fig.personInr)} taken`} />
        <Stat label="Valid" tone="ok" value={inrShort(fig.earned)} note={`${num(fig.earnedLines)} lines not disputed`} />
      </div>

      <div className="sg-toolbar">
        <TextField size="sm" className="sg-toolbar__search" placeholder="Search D006, A020, R02, S061 or the note" value={q} onChange={(e) => setQ(e.target.value)} prefix={<Icon icon={SearchIcon} size={14} />} clearable onClear={() => setQ("")} aria-label="Search deductions" />
        {!fixedRoute && (
          <SegmentedControl
            size="sm"
            aria-label="Where it went"
            value={route}
            onChange={setRoute}
            options={[
              { value: "", label: "All" },
              { value: "auto_filed", label: "Filed" },
              { value: "analyst", label: "Person" },
              { value: "review_data", label: "Data" },
              { value: "none", label: "Valid" },
            ]}
          />
        )}
        <Select size="sm" className="sg-toolbar__case" aria-label="Finding" options={caseOptions} value={caseKey} onChange={setCaseKey} placeholder="Every finding" />
      </div>

      <div className="sg-list" data-stale={list.stale || undefined} aria-busy={list.loading || undefined}>
        {list.error ? (
          <ErrorBox error={list.error} />
        ) : !list.data ? (
          <Skeleton what="Reading the lines"><div style={{ padding: 14 }}><SkTable rows={12} cols={7} /></div></Skeleton>
        ) : !rows.length ? (
          <EmptyState icon={ReceiptIcon} title="No lines here" text="Nothing matches the search and filters. Clear them to see every line." />
        ) : (
          <DataTable<DeductionRow>
            flat
            label="Deductions"
            rows={rows}
            limit={5000}
            rowKey={(r) => r.deduction_id}
            selected={id}
            onRow={(r) => open(r.deduction_id)}
            columns={[
              { key: "deduction_id", label: "Line", render: (r) => <b className="mono">{r.deduction_id}</b> },
              { key: "retailer_id", label: "Retailer", render: (r) => <span className="sg-cell-clip">{retailers[r.retailer_id] ?? r.retailer_id} <span className="muted mono small">{r.retailer_id}</span></span> },
              { key: "period_start", label: "Month", render: (r) => <span className="sg-nowrap">{monthName((r.period_start ?? "").slice(0, 7))}</span> },
              { key: "agreement_ids", label: "Agreement", render: (r) => (r.agreement_ids.length ? <span className="mono small">{r.agreement_ids.join(" + ")}</span> : <span className="muted">–</span>) },
              { key: "reason", label: "Finding", render: (r) => <Badge tone={findingTone(r)} title={findingHint(r)}>{findingLabel(r)}</Badge> },
              { key: "route", label: "Where it went", render: (r) => <RouteBadge route={r.route} /> },
              { key: "amount", label: "Taken ₹", num: true, render: (r) => num(r.amount) },
              { key: "disputable_amount", label: "Disputable ₹", num: true, render: (r) => (r.disputable_amount ? <b>{num(r.disputable_amount)}</b> : <span className="muted">–</span>) },
            ]}
          />
        )}
      </div>

      <SidePanel
        open={!!id}
        onClose={close}
        title={id ? `Deduction ${id}` : "Deduction"}
        itemKey={id}
        position={near.index >= 0 ? `${num(near.index + 1)} of ${num(rows.length)}` : undefined}
        onPrev={near.prev ? () => open(near.prev!.deduction_id) : undefined}
        onNext={near.next ? () => open(near.next!.deduction_id) : undefined}
      >
        {id && <DeductionDetail id={id} retailers={retailers} />}
      </SidePanel>
    </div>
  );
}

/** A figure in the strip over the list: a label, the figure, a quiet note; a thin top edge in the theme's colour for its kind */
function Stat({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: "ok" | "err" | "gold" }) {
  return (
    <div className="sg-stat" data-tone={tone}>
      <span className="sg-stat__label">{label}</span>
      <span className="sg-stat__value"><CountUp text={value} /></span>
      {note && <span className="sg-stat__note">{note}</span>}
    </div>
  );
}

/** The finding as a pill: green when valid, red when invalid or partial, amber while the analyst decides */
function findingTone(r: DeductionRow): "success" | "danger" | "warning" | "neutral" {
  if (r.route === "none" || r.finding === "valid") return "success";
  if (r.route === "analyst") return "warning";
  if (r.route === "review_data") return "neutral";
  return "danger";
}

/** The findings of the statement, rule 1 to 7 then valid, and its planted cases: what each means is its description */
function caseOptionsOf(cases: CaseGroup[]) {
  return [
    { value: "", label: "Every finding" },
    ...cases.filter((c) => c.key && c.count > 0).map((c) => ({ value: c.key, label: `${c.title} (${c.count})`, description: c.note || c.group })),
  ];
}

/** Fix one data error in place: a cell, a copied row, or a deal's terms. Every fix is kept with a backup on the server */
function FixForm({ issue, onFixed }: { issue: DataIssue; onFixed: (message: string) => void }) {
  const session = useSession();
  const form = issue.fix_form;
  const [value, setValue] = useState(form?.type === "cell" ? form.old : "");
  const [terms, setTerms] = useState<Record<string, string>>(form?.type === "terms" ? { ...form.suggest } : {});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  if (!form) return <div className="small muted">This one can't be fixed here: correct it in the source file or export, then run again.</div>;
  const send = async (body: Record<string, unknown>) => {
    setBusy(true);
    setErr("");
    try {
      const res = await api<{ message: string }>("/api/data/fix", { method: "POST", body: { ...body, file: issue.file, by: session?.email ?? "" } });
      onFixed(res.message);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  let body: ReactNode = null;
  if (form.type === "cell") {
    const save = () => send({ action: "set", line: issue.line, record: issue.record, column: form.column, old: form.old, value });
    body = (
      <div className="sg-fix__row">
        {form.input === "bool" ? (
          <Select size="sm" aria-label={form.column} value={value} onChange={setValue} options={[{ value: "true", label: "true" }, { value: "false", label: "false" }, { value: "", label: "(empty: not checked)" }]} />
        ) : (
          <TextField
            size="sm"
            aria-label={form.column}
            type={form.input === "date" ? "date" : "text"}
            inputMode={form.input === "percent" ? "decimal" : undefined}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            suffix={form.input === "percent" ? "%" : undefined}
            placeholder={form.input === "store" ? "S0008" : form.input === "percent" ? "0 to 100, or empty" : undefined}
          />
        )}
        <Button variant="primary" size="sm" disabled={busy || value === form.old} onClick={save}>{`Save ${form.column}`}</Button>
      </div>
    );
  } else if (form.type === "delete_copy") {
    const copy = form.lines[form.lines.length - 1];
    body = (
      <div className="sg-fix__row">
        <Button variant="primary" size="sm" disabled={busy} onClick={() => send({ action: "delete_copy", line: copy, record: issue.record })}>{`Delete the copy on line ${copy}`}</Button>
        <span className="small muted">{`Line ${form.lines[0]} stays.`}</span>
      </div>
    );
  } else {
    const label: Record<string, string> = { monthly_fee_inr: "Monthly fee (₹)", compliance_threshold_pct: "Compliance target (%)", shelf_share_pct: "Agreed shelf share (%)", start_date: "Term starts", end_date: "Term ends" };
    const complete = form.fields.every((f) => (terms[f] ?? "").trim() !== "");
    body = (
      <div className="sg-fix__row">
        {form.fields.map((f) => (
          <TextField
            key={f}
            size="sm"
            label={label[f] ?? f}
            type={f.endsWith("_date") ? "date" : "text"}
            inputMode={f.endsWith("_date") ? undefined : "decimal"}
            value={terms[f] ?? ""}
            onChange={(e) => setTerms({ ...terms, [f]: e.target.value })}
          />
        ))}
        <Button variant="primary" size="sm" disabled={busy || !complete} onClick={() => send({ action: "terms", values: terms })}>Save the corrected terms</Button>
      </div>
    );
  }
  return (
    <div className="sg-fix">
      <b>Fix it here</b>
      {body}
      {form.type === "terms" && <span className="small muted">Added as a "Corrections made in ShelfGuard" table at the end of the document; the signed text stays as it is.</span>}
      {err && <span className="small sev-error">{err}</span>}
    </div>
  );
}

/** The data errors a held line rests on, in plain words, each with its fix; then Run again */
function HeldBecause({ r, onChanged }: { r: Detail; onChanged: () => void }) {
  const issues = r.data_issues ?? [];
  const [done, setDone] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [runErr, setRunErr] = useState("");
  const runAgain = async () => {
    setBusy(true);
    setRunErr("");
    try {
      await startPipeline();
      for (;;) {
        await new Promise((ok) => window.setTimeout(ok, 1500));
        const j = await readJob();
        if (!running(j)) break;
      }
      refreshAll();
      onChanged();
    } catch (e) {
      setRunErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  const fixed = (message: string) => {
    setDone((d) => [...d, message]);
    onChanged();
  };
  return (
    <section className="sg-block" aria-label="The data problem behind this line">
      <h3 className="sg-h3">{issues.length ? "The data problem, and how to fix it" : "The data was fixed"}</h3>
      {issues.map((i) => (
        <div key={`${i.file}-${i.line}-${i.kind}`} className="sg-flag sg-issue" data-tone="danger">
          <Icon icon={DatabaseZapIcon} size={16} />
          <div className="sg-issue__body">
            <div>
              <b>{humanize(i.kind)}</b>
              <span className="small muted">
                {" · "}<span className="mono">{i.file}{i.line ? `, line ${i.line}` : ""}</span>{i.record ? ` · ${i.record}` : ""}
              </span>
            </div>
            <div>{i.detail}. {i.meaning}</div>
            {i.fields.length > 0 && (
              <dl className="sg-issue__row" aria-label={`Line ${i.line} of ${i.file}`}>
                {i.fields.map(([name, value]) => (
                  <div key={name} data-bad={name === i.bad_field || undefined}>
                    <dt>{name}</dt>
                    <dd className="mono">{value === "" ? "(empty)" : value}</dd>
                  </div>
                ))}
              </dl>
            )}
            <div className="small">{i.why}</div>
            <FixForm issue={i} onFixed={fixed} />
          </div>
        </div>
      ))}
      {done.map((m) => (
        <div key={m} className="sg-flag" data-tone="ok">
          <Icon icon={CheckIcon} size={16} />
          <div>{m}</div>
        </div>
      ))}
      {(done.length > 0 || issues.length === 0) && (
        <div className="sg-fix__row">
          <span className="small">{issues.length ? "Fix the rest, or run again now to re-check what is fixed." : `Run again so ${r.deduction_id} is checked with the corrected data.`}</span>
          <Button variant="primary" size="sm" icon={<Icon icon={PlayIcon} />} disabled={busy} onClick={runAgain}>{busy ? "Running…" : "Run again"}</Button>
        </div>
      )}
      {runErr && <span className="small sev-error">{runErr}</span>}
      <div>
        <Button variant="ghost" size="sm" onClick={() => navigate(sectionPath("quality"))}>See every data issue on Data quality</Button>
      </div>
    </section>
  );
}

/** The line's brief, labelled by who wrote it: the rule trace, or a model (only when a model was called) */
function Brief({ r }: { r: Detail }) {
  if (!r.analyst_brief) return null;
  const byModel = r.brief_by === "model";
  return (
    <div className="sg-flag" data-tone={byModel ? "ai" : undefined}>
      <Icon icon={byModel ? SparklesIcon : ClipboardListIcon} size={16} />
      <div><b>{byModel ? "AI brief." : "Summary, written by the rules."}</b> {r.analyst_brief}</div>
    </div>
  );
}

export function DeductionDetail({ id, retailers }: { id: string; retailers: Record<string, string> }) {
  const d = useApi<Detail>(`/api/deductions/${encodeURIComponent(id)}`);
  if (d.error && !d.data) return <div className="sg-detail"><ErrorBox error={d.error} /></div>;
  if (!d.data) return <SkDetail what={`Opening ${id}`} />;
  const r = d.data;
  const held = r.route === "review_data";
  const rest = (
    <>
      {r.signals.map((s) => (
        <div key={s} className="sg-flag">
          <Icon icon={s.startsWith("agent") ? SparklesIcon : TrendingUpIcon} size={16} />
          <div>{s}</div>
        </div>
      ))}
      {r.injection && (
        <div className="sg-flag">
          <Icon icon={AlertIcon} size={16} />
          <div><b>The note tried to steer the match.</b> That sentence was removed before the codes were read{r.cleaned_note ? `: "${r.cleaned_note}"` : "."}</div>
        </div>
      )}

      <section className="sg-block">
      <h3 className="sg-h3">The finding rules, in order</h3>
      <p className="small muted" style={{ margin: "0 0 8px" }}>{`${findingHint(r)} The first rule that applies decides; if none applies, the deduction is valid.`}</p>
      <ol className="sg-checks">
        {r.checks.map((c) => (
          <li key={c.title} className="sg-check" data-status={c.status}>
            <StatusIcon status={c.status} />
            <div>
              <span className="sg-check__title">{c.title}</span>
              <p className="sg-check__detail">{c.detail}</p>
            </div>
          </li>
        ))}
      </ol>
      </section>

      <section className="sg-block">
      <h3 className="sg-h3">The note</h3>
      <p className="sg-quote">{r.reference_text}</p>
      </section>

      {r.terms.length > 0 && (
        <section className="sg-block">
          <h3 className="sg-h3">The deal, after amendments</h3>
          {r.terms.map((t) => (
            <dl key={t.agreement_id} className="sg-dl">
              <dt>Agreement</dt>
              <dd>
                <button type="button" className="sg-link" onClick={() => navigate(sectionPath("agreements", t.agreement_id))}>{t.agreement_id}</button>
                {t.files.length > 1 && <span className="muted small">{`  as amended by ${t.files.slice(1).join(", ")}`}</span>}
              </dd>
              <dt>Promotion</dt>
              <dd>{t.promo_code} · {t.mechanic.replace(/_/g, " ")}{t.shelf_share ? ` · shelf share ${t.shelf_share}%` : ""}</dd>
              <dt>Dates</dt>
              <dd>{t.dates}</dd>
              <dt>Fee</dt>
              <dd>{inr(t.fee)} a month · compliance {t.threshold_pct}%</dd>
              <dt>Shops</dt>
              <dd className="mono small">{t.stores.join(" ")}</dd>
              {Object.keys(t.changed).length > 0 && (
                <>
                  <dt>Changed by</dt>
                  <dd>{Object.entries(t.changed).map(([k, f]) => `${k.replace(/_/g, " ")} (${f})`).join(", ")}</dd>
                </>
              )}
            </dl>
          ))}
        </section>
      )}

      <section className="sg-block">
      <h3 className="sg-h3">Sales</h3>
      <p className="small" style={{ margin: 0 }}>
        {num(r.sales_units)} units in those shops that period.{r.sales_context ? ` Lift: ${r.sales_context}.` : ""} Supporting only: sales never decide a finding.
      </p>
      </section>

      {r.visits.length > 0 && (
        <section className="sg-block">
          <h3 className="sg-h3">{`Visits that month (${r.visits.length} of ${r.visit_total})`}</h3>
          <DataTable
            label="Visits"
            rows={r.visits}
            rowKey={(v) => v.visit_id}
            limit={60}
            columns={[
              { key: "visit_id", label: "Visit", render: (v) => <span className="mono">{v.visit_id}</span> },
              { key: "store_id", label: "Shop", render: (v) => <span className="mono">{v.store_id}{v.cited ? "" : " ·"}</span> },
              { key: "date", label: "Date" },
              { key: "display", label: "Display", render: (v) => yesNo(v.display) },
              { key: "price", label: "Promo price", render: (v) => yesNo(v.price) },
              { key: "shelf", label: "Shelf %", num: true },
              { key: "out_of_stock", label: "Out of stock", render: (v) => yesNo(v.out_of_stock) },
              { key: "notes", label: "Rep's note", render: (v) => <span className="small">{v.notes}</span> },
            ]}
          />
        </section>
      )}

      {r.evidence.length > 0 && (
        <section className="sg-block">
          <h3 className="sg-h3">Evidence in the pack</h3>
          <ul className="sg-checks">
            {r.evidence.map((e, i) => (
              <li key={i} className="small">
                <b>{e.source}</b> {e.id}
                {e.quote ? <span className="muted"> – {e.quote}</span> : null}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
  return (
    <article className="sg-detail" aria-labelledby="sg-d-title" data-stale={d.stale || undefined} aria-busy={d.stale || undefined}>
      <div className="sg-dhead">
        <div style={{ display: "grid", gap: 4 }}>
          <h2 id="sg-d-title">
            <span className="mono">{r.deduction_id}</span>
            <Badge tone={findingTone(r)} title={findingHint(r)}>{findingLabel(r)}</Badge>
            <RouteBadge route={r.route} />
            {r.miss && <Badge tone="danger">Differs from the key</Badge>}
          </h2>
          <span className="small muted">
            {retailers[r.retailer_id] ?? r.retailer_id} ({r.retailer_id}) · invoice {r.invoice_id} · {r.period_start} to {r.period_end} · {r.matched_by === "named" ? "deal named in the note" : r.matched_by === "structural" ? "matched by shops and month" : r.matched_by}
          </span>
        </div>
        <div style={{ textAlign: "right" }}>
          <div className="report__stat-value">{inr(r.route === "auto_filed" ? r.disputable_amount : r.amount)}</div>
          <span className="small muted">{r.route === "auto_filed" ? `disputed of ${inr(r.amount)} taken` : r.disputable_amount ? `${inr(r.disputable_amount)} disputable` : "taken"}</span>
        </div>
      </div>

      {held ? (
        <>
          <div className="sg-route" data-route={r.route}>
            {r.held_always
              ? r.route_text
              : `On hold: ${r.deduction_id} rests on data with an error, so it is neither disputed nor approved. Without the hold the rules would say: ${findingLabel(r)}. Fix the data below, then run again.`}
          </div>
          <HeldBecause r={r} onChanged={d.reload} />
          <details className="sg-more">
            <summary>Show the full check (rules, deal, visits, note)</summary>
            <p className="sg-story">{r.story}</p>
            <Brief r={r} />
            {rest}
          </details>
        </>
      ) : (
        <>
          <p className="sg-story">{r.story}</p>
          <div className="sg-route" data-route={r.route}>{r.route_text}</div>
          <Brief r={r} />
          {r.data_quality && (
            <div className="sg-flag" data-tone="danger">
              <Icon icon={DatabaseZapIcon} size={16} />
              <div><b>Data quality.</b> {r.data_quality}</div>
            </div>
          )}
          {rest}
        </>
      )}
    </article>
  );
}

const yesNo = (v: boolean | null) => (v == null ? <span className="muted">–</span> : v ? "yes" : "no");
