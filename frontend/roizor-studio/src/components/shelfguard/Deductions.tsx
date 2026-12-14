/*
 * Deductions: one view for All deductions, the Analyst queue, Review data and Disputes – a filtered table on the left,
 * the selected line on the right. The line shows its story, where it went and why, each rule check with the numbers
 * behind it, the analyst brief, data-quality and sales flags, the deal's terms after amendments, and the visits.
 */
import { useMemo, useState } from "react";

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
import { DataTable, ErrorBox, Loading, RouteBadge, StatusIcon } from "./parts";

const ROUTE_FOR: Partial<Record<SectionId, string>> = { analyst: "analyst", disputes: "auto_filed" };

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
  const rows = list.data ?? [];
  const total = rows.reduce((t, r) => t + (r.route === "auto_filed" ? r.disputable_amount : r.amount), 0);
  const caseOptions = useMemo(() => caseOptionsOf(overview?.cases ?? []), [overview]);
  const open = (r: DeductionRow) => navigate(`${sectionPath(section, r.deduction_id)}${caseKey ? `?case=${encodeURIComponent(caseKey)}` : ""}`);

  return (
    <div className="sg-split">
      <div className="sg-pane" style={{ maxHeight: "calc(100vh - 150px)" }}>
        <div className="sg-pane__head">
          <TextField size="sm" placeholder="Search D006, A020, R02, S061 or the note" value={q} onChange={(e) => setQ(e.target.value)} prefix={<Icon icon={SearchIcon} size={14} />} clearable onClear={() => setQ("")} aria-label="Search deductions" />
          {!fixedRoute && (
            <SegmentedControl
              size="sm"
              aria-label="Where it went"
              value={route}
              onChange={setRoute}
              fullWidth
              options={[
                { value: "", label: "All" },
                { value: "auto_filed", label: "Filed" },
                { value: "analyst", label: "Person" },
                { value: "review_data", label: "Data" },
                { value: "none", label: "Earned" },
              ]}
            />
          )}
          <Select size="sm" aria-label="Case" options={caseOptions} value={caseKey} onChange={setCaseKey} placeholder="Every case" />
          <span className="small muted">
            {list.loading && !list.data ? "Loading…" : `${num(rows.length)} lines · ${inr(total)} ${fixedRoute === "auto_filed" ? "disputed" : "taken"}`}
          </span>
        </div>
        <div className="sg-pane__list" style={{ padding: 0 }}>
          {list.error ? (
            <div style={{ padding: 12 }}><ErrorBox error={list.error} /></div>
          ) : (
            <DataTable<DeductionRow>
              flat
              label="Deductions"
              rows={rows}
              rowKey={(r) => r.deduction_id}
              selected={id}
              onRow={open}
              columns={[
                { key: "deduction_id", label: "Line", render: (r) => <b className="mono">{r.deduction_id}</b> },
                { key: "retailer_id", label: "Retailer", render: (r) => <span title={retailers[r.retailer_id]}>{retailers[r.retailer_id] ?? r.retailer_id}</span> },
                { key: "reason", label: "Finding", render: (r) => <span className="small">{findingLabel(r)}</span> },
                { key: "amount", label: "₹", num: true, render: (r) => (r.route === "auto_filed" ? <b>{num(r.disputable_amount)}</b> : num(r.amount)) },
              ]}
            />
          )}
        </div>
      </div>
      {id ? (
        <DeductionDetail id={id} retailers={retailers} />
      ) : (
        <div className="sg-detail">
          <EmptyState icon={ReceiptIcon} title="Pick a line" text="Its story, the rule checks with their numbers, the deal's terms after amendments, and the visits that prove it or don't." />
        </div>
      )}
    </div>
  );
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
  if (!d.data) return <div className="sg-detail"><Loading what={`Opening ${id}`} /></div>;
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

      <h3 className="sg-h3">The note</h3>
      <p className="sg-quote">{r.reference_text}</p>

      {r.terms.length > 0 && (
        <>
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
        </>
      )}

      <h3 className="sg-h3">Sales</h3>
      <p className="small" style={{ margin: 0 }}>
        {num(r.sales_units)} units in those shops that period.{r.sales_context ? ` Lift: ${r.sales_context}.` : ""} Supporting only: sales never decide a finding.
      </p>

      {r.visits.length > 0 && (
        <>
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
        </>
      )}

      {r.evidence.length > 0 && (
        <>
          <h3 className="sg-h3">Evidence in the pack</h3>
          <ul className="sg-checks">
            {r.evidence.map((e, i) => (
              <li key={i} className="small">
                <b>{e.source}</b> {e.id}
                {e.quote ? <span className="muted"> – {e.quote}</span> : null}
              </li>
            ))}
          </ul>
        </>
      )}
    </article>
  );
}

const yesNo = (v: boolean | null) => (v == null ? <span className="muted">–</span> : v ? "yes" : "no");
