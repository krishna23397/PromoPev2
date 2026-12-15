/*
 * Deductions: one view for All deductions, the Analyst queue, Review data and Disputes – a filtered table on the left,
 * the selected line on the right. The line shows its story, where it went and why, each rule check with the numbers
 * behind it, the analyst brief, data-quality and sales flags, the deal's terms after amendments, and the visits.
 */
import { useEffect, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { TextField } from "@/components/ui/text-field";
import { EmptyState } from "@/components/ui/empty-state";
import { Icon } from "@/components/studio/Icon";
import { AlertIcon, DatabaseZapIcon, ReceiptIcon, SearchIcon, SparklesIcon, TrendingUpIcon } from "@/lib/icons";
import { navigate } from "@/lib/router";
import {
  inr,
  inrShort,
  num,
  findingLabel,
  sectionPath,
  useApi,
  type CaseGroup,
  type DeductionDetail as Detail,
  type DeductionRow,
  type Overview,
  type SectionId,
} from "@/lib/shelfguard";
import { CountUp, DataTable, ErrorBox, RouteBadge, StatusIcon } from "./parts";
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
  const open = (r: DeductionRow, replace = false) => navigate(`${sectionPath(section, r.deduction_id)}${window.location.search}`, { replace });

  // No empty "pick a line": the first line opens with the list (and again when a filter leaves the open one out)
  useEffect(() => {
    if (rows.length && (!id || !rows.some((r) => r.deduction_id === id))) open(rows[0], true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows]);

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
        <Stat label="Lines" value={num(rows.length)} note={list.loading && !list.data ? "loading…" : rows.length === overview?.deductions ? "every line" : `of ${num(overview?.deductions ?? 0)}`} />
        <Stat label="Taken by retailers" value={inrShort(fig.taken)} note={inr(fig.taken)} />
        <Stat label="Disputed" tone="err" value={inrShort(fig.disputed)} note={`${num(fig.filed)} lines filed with evidence`} />
        <Stat label="With a person" tone="gold" value={num(fig.person)} note={`${inrShort(fig.personInr)} taken`} />
        <Stat label="Earned" tone="ok" value={inrShort(fig.earned)} note={`${num(fig.earnedLines)} lines left alone`} />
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
              { value: "none", label: "Earned" },
            ]}
          />
        )}
        <Select size="sm" className="sg-toolbar__case" aria-label="Case" options={caseOptions} value={caseKey} onChange={setCaseKey} placeholder="Every case" />
      </div>

      <div className="sg-split">
        <div className="sg-pane sg-pane--list">
          <div className="sg-pane__list" style={{ padding: 0 }}>
            {list.error ? (
              <div style={{ padding: 12 }}><ErrorBox error={list.error} /></div>
            ) : list.loading && !list.data ? (
              <Skeleton what="Reading the lines"><div style={{ padding: 14 }}><SkTable rows={12} cols={4} /></div></Skeleton>
            ) : (
              <DataTable<DeductionRow>
                flat
                label="Deductions"
                rows={rows}
                rowKey={(r) => r.deduction_id}
                selected={id}
                onRow={(r) => open(r)}
                columns={[
                  { key: "deduction_id", label: "Line", render: (r) => <b className="mono">{r.deduction_id}</b> },
                  { key: "retailer_id", label: "Retailer", render: (r) => <span className="sg-cell-clip" title={retailers[r.retailer_id]}>{retailers[r.retailer_id] ?? r.retailer_id}</span> },
                  { key: "reason", label: "Finding", render: (r) => <Badge tone={findingTone(r)}>{findingLabel(r)}</Badge> },
                  { key: "amount", label: "₹", num: true, render: (r) => (r.route === "auto_filed" ? <b title={`${inr(r.disputable_amount)} disputed of ${inr(r.amount)} taken`}>{num(r.disputable_amount)}</b> : num(r.amount)) },
                ]}
              />
            )}
          </div>
        </div>
        {id ? (
          <DeductionDetail id={id} retailers={retailers} />
        ) : (
          list.data && !rows.length ? (
            <div className="sg-detail">
              <EmptyState icon={ReceiptIcon} title="No lines here" text="Nothing matches the search and filters. Clear them to see every line." />
            </div>
          ) : (
            <SkDetail what="Opening the first line" />
          )
        )}
      </div>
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

/** The finding as a pill: green when the retailer earned it, red when it is unearned, amber while a person decides */
function findingTone(r: DeductionRow): "success" | "danger" | "warning" | "neutral" {
  if (r.route === "none" || r.finding === "valid") return "success";
  if (r.route === "analyst") return "warning";
  if (r.route === "review_data") return "neutral";
  return "danger";
}

function caseOptionsOf(cases: CaseGroup[]) {
  return [
    { value: "", label: "Every case" },
    ...cases.filter((c) => c.key && c.count > 0).map((c) => ({ value: c.key, label: `${c.title} (${c.count})`, description: c.group })),
  ];
}

export function DeductionDetail({ id, retailers }: { id: string; retailers: Record<string, string> }) {
  const d = useApi<Detail>(`/api/deductions/${encodeURIComponent(id)}`);
  if (d.error) return <div className="sg-detail"><ErrorBox error={d.error} /></div>;
  if (!d.data) return <SkDetail what={`Opening ${id}`} />;
  const r = d.data;
  return (
    <article className="sg-detail" aria-labelledby="sg-d-title">
      <div className="sg-dhead">
        <div style={{ display: "grid", gap: 4 }}>
          <h2 id="sg-d-title">
            <span className="mono">{r.deduction_id}</span>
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

      <p className="sg-story">{r.story}</p>
      <div className="sg-route" data-route={r.route}>
        {r.route === "review_data" ? "Held for REVIEW DATA: the data-quality gate is on, and this line rests on data with an error. Fix the data, then run again." : r.route_text}
      </div>

      {r.analyst_brief && (
        <div className="sg-flag" data-tone="ai">
          <Icon icon={SparklesIcon} size={16} />
          <div><b>Analyst brief.</b> {r.analyst_brief}</div>
        </div>
      )}
      {r.data_quality && (
        <div className="sg-flag" data-tone="danger">
          <Icon icon={DatabaseZapIcon} size={16} />
          <div><b>Data quality.</b> {r.data_quality}</div>
        </div>
      )}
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
      <h3 className="sg-h3">The checks, in order</h3>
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
    </article>
  );
}

const yesNo = (v: boolean | null) => (v == null ? <span className="muted">–</span> : v ? "yes" : "no");
