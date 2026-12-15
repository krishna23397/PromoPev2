/*
 * Agreements: every deal in a full-width table (its amendments as chips); the one pressed opens in a side panel – the
 * signed sentence, its terms block (with what each amendment changed), the deductions that cite it, and any data-quality issue on it.
 */
import { useCallback, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { TextField } from "@/components/ui/text-field";
import { Icon } from "@/components/studio/Icon";
import { DatabaseZapIcon, FileTextIcon, ScrollTextIcon, SearchIcon } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { findingLabel, inr, num, sectionPath, useApi, type AgreementDetail, type AgreementSummary, type Quality } from "@/lib/shelfguard";
import { DataTable, ErrorBox, RouteBadge } from "./parts";
import { SkDetail, SkTable, Skeleton } from "./Skeleton";
import { SidePanel, neighbours } from "./SidePanel";

export function AgreementsView({ id }: { id: string | null }) {
  const list = useApi<AgreementSummary[]>("/api/agreements");
  const [q, setQ] = useState("");
  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (list.data ?? []).filter((a) => !t || [a.agreement_id, a.retailer, a.retailer_id, a.promo_code, a.mechanic].some((v) => v.toLowerCase().includes(t)));
  }, [list.data, q]);
  // Which document leads in the panel: the base, or the amendment pressed in the list
  const [doc, setDoc] = useState<string | null>(null);
  const open = (agreementId: string, file: string | null = null) => {
    setDoc(file);
    navigate(sectionPath("agreements", agreementId));
  };
  const close = useCallback(() => navigate(sectionPath("agreements")), []);
  const near = neighbours(shown, (a) => a.agreement_id, id);

  return (
    <div className="sg-deductions">
      <div className="sg-toolbar">
        <TextField size="sm" className="sg-toolbar__search" placeholder="A003, MoreMart, PC-1003" value={q} onChange={(e) => setQ(e.target.value)} prefix={<Icon icon={SearchIcon} size={14} />} clearable onClear={() => setQ("")} aria-label="Search agreements" />
        <span className="small muted">{list.data ? `${num(shown.length)} agreements` : ""}</span>
      </div>
      <div className="sg-list" data-stale={list.stale || undefined} aria-busy={list.loading || undefined}>
        {list.error ? (
          <ErrorBox error={list.error} />
        ) : !list.data ? (
          <Skeleton what="Reading the agreements"><div style={{ padding: 14 }}><SkTable rows={12} cols={7} /></div></Skeleton>
        ) : !shown.length ? (
          <EmptyState icon={ScrollTextIcon} title="No agreements here" text={q ? "Nothing matches the search." : "No agreement in this data covers the filter's retailers and months."} />
        ) : (
          <DataTable<AgreementSummary>
            flat
            label="Agreements"
            rows={shown}
            limit={5000}
            rowKey={(a) => a.agreement_id}
            selected={id}
            onRow={(a) => open(a.agreement_id)}
            columns={[
              { key: "agreement_id", label: "Agreement", render: (a) => <b className="mono">{a.agreement_id}</b> },
              { key: "retailer", label: "Retailer", render: (a) => <span className="sg-cell-clip">{a.retailer || a.retailer_id} <span className="muted mono small">{a.retailer_id}</span></span> },
              { key: "promo_code", label: "Promo code", render: (a) => <span className="mono small">{a.promo_code || "–"}</span> },
              { key: "mechanic", label: "Mechanic", render: (a) => (a.has_base ? a.mechanic.replace(/_/g, " ") : <span className="muted">amendment only</span>) },
              { key: "start_date", label: "Runs", render: (a) => <span className="sg-nowrap small">{a.start_date && a.end_date ? `${a.start_date} to ${a.end_date}` : "–"}</span> },
              { key: "monthly_fee_inr", label: "Fee ₹ a month", num: true, render: (a) => (a.monthly_fee_inr ? num(Number(a.monthly_fee_inr)) : "–") },
              {
                key: "files",
                label: "Amendments",
                render: (a) => {
                  const amendments = a.files.slice(a.has_base ? 1 : 0);
                  return amendments.length ? (
                    <span className="sg-chips">
                      {amendments.map((f) => (
                        <button key={f} type="button" className="sg-chip-btn" onClick={(e) => (e.stopPropagation(), open(a.agreement_id, f))} title={`Open ${f}.md first`}>
                          <Badge tone={id === a.agreement_id && doc === f ? "purple" : "neutral"}>{`#${f.split("_amend_")[1] ?? f}`}</Badge>
                        </button>
                      ))}
                    </span>
                  ) : (
                    <span className="muted">–</span>
                  );
                },
              },
              { key: "deductions", label: "Deductions", num: true, render: (a) => (a.deductions ? num(a.deductions) : <span className="muted">–</span>) },
              { key: "disputable_inr", label: "Disputable ₹", num: true, render: (a) => (a.disputable_inr ? <b>{num(a.disputable_inr)}</b> : <span className="muted">–</span>) },
            ]}
          />
        )}
      </div>
      <SidePanel
        open={!!id}
        onClose={close}
        title={id ? `Agreement ${id}` : "Agreement"}
        itemKey={id}
        position={near.index >= 0 ? `${num(near.index + 1)} of ${num(shown.length)}` : undefined}
        onPrev={near.prev ? () => open(near.prev!.agreement_id) : undefined}
        onNext={near.next ? () => open(near.next!.agreement_id) : undefined}
      >
        {id && <AgreementDoc id={id} focus={doc} />}
      </SidePanel>
    </div>
  );
}

function AgreementDoc({ id, focus }: { id: string; focus: string | null }) {
  const d = useApi<AgreementDetail>(`/api/agreements/${encodeURIComponent(id)}`);
  const quality = useApi<Quality>("/api/quality");
  if (d.error && !d.data) return <div className="sg-detail"><ErrorBox error={d.error} /></div>;
  if (!d.data) return <SkDetail what={`Opening ${id}`} />;
  const a = d.data;
  const issues = (quality.data?.issues ?? []).filter((i) => i.agreement_ids.split("|").includes(id) || i.id === id || i.id.startsWith(`${id}_amend_`));
  // What each amendment changed: its own terms, less the ids
  const changed = new Set(a.documents.slice(1).flatMap((x) => Object.keys(x.terms).filter((k) => k !== "agreement_id" && k !== "amendment")));
  const docs = focus ? [...a.documents.filter((x) => x.file === focus), ...a.documents.filter((x) => x.file !== focus)] : a.documents;
  return (
    <article className="sg-detail" aria-labelledby="sg-a-title" data-stale={d.stale || undefined} aria-busy={d.stale || undefined}>
      <div className="sg-dhead">
        <div style={{ display: "grid", gap: 4 }}>
          <h2 id="sg-a-title">{a.agreement_id}</h2>
          <span className="muted">{`${num(a.deductions.length)} ${a.deductions.length === 1 ? "deduction cites" : "deductions cite"} this agreement · ${inr(a.disputable_inr)} disputable`}</span>
        </div>
        <div className="sg-chips">
          {a.documents.map((x) => (
            <Badge key={x.file} tone={x.file === focus ? "purple" : "neutral"} icon={<Icon icon={FileTextIcon} size={12} />}>{`${x.file}.md`}</Badge>
          ))}
        </div>
      </div>

      {issues.map((i, n) => (
        <div key={n} className="sg-flag" data-tone={i.severity === "error" ? "danger" : undefined}>
          <Icon icon={DatabaseZapIcon} size={16} />
          <div>
            <b>{i.kind.replace(/_/g, " ")}</b> in {i.file}: {i.detail}. <span className="muted">{i.impact}</span>
          </div>
        </div>
      ))}

      {docs.map((x) => {
        const [title, ...rest] = x.text.split("\n");
        const prose = rest.join("\n").split("## Terms")[0].trim();
        const isAmend = x.file.includes("_amend_");
        return (
          <section key={x.file} className="sg-doc" aria-label={x.file}>
            <span className="sg-doc__title">
              <Icon icon={isAmend ? FileTextIcon : ScrollTextIcon} size={16} />
              {title.replace(/^#\s*/, "")}
            </span>
            {prose && <p className="sg-doc__prose">{prose}</p>}
            {Object.keys(x.terms).length > 0 ? (
              <dl className="sg-doc__terms">
                {Object.entries(x.terms).map(([k, v]) => (
                  <Term key={k} k={k} v={v} changed={!isAmend && changed.has(k)} />
                ))}
              </dl>
            ) : (
              <pre className="sg-log mono">{x.text}</pre>
            )}
          </section>
        );
      })}
      {changed.size > 0 && <p className="small muted" style={{ margin: 0 }}>Terms in purple were later replaced by an amendment; the amendment's value is the one ShelfGuard applies.</p>}

      <h3 className="sg-h3">Deductions that cite it</h3>
      <DataTable
        label="Deductions citing this agreement"
        rows={a.deductions}
        rowKey={(r) => r.deduction_id}
        onRow={(r) => navigate(sectionPath("deductions", r.deduction_id))}
        columns={[
          { key: "deduction_id", label: "Line", render: (r) => <b className="mono">{r.deduction_id}</b> },
          { key: "period_start", label: "Month", render: (r) => (r.period_start ?? "").slice(0, 7) },
          { key: "amount", label: "Taken ₹", num: true },
          { key: "reason", label: "Finding", render: (r) => findingLabel(r) },
          { key: "disputable_amount", label: "Disputable ₹", num: true },
          { key: "route", label: "Where it went", render: (r) => <RouteBadge route={r.route} /> },
        ]}
      />
    </article>
  );
}

const LABELS: Record<string, string> = {
  agreement_id: "Agreement",
  retailer_id: "Retailer",
  retailer_name: "Retailer name",
  promo_code: "Promotion code",
  mechanic: "Mechanic",
  start_date: "Start date",
  end_date: "End date",
  monthly_fee_inr: "Monthly fee",
  compliance_threshold_pct: "Minimum compliance",
  shelf_share_pct: "Shelf share",
  cluster: "Cluster",
  stores: "Stores",
  products: "Products",
  amendment: "Amendment",
};

function Term({ k, v, changed }: { k: string; v: string; changed: boolean }) {
  const value =
    k === "monthly_fee_inr" && /^\d+$/.test(v) ? inr(Number(v)) : k.endsWith("_pct") && /^\d+$/.test(v) ? `${v}%` : k === "stores" || k === "products" ? v.split("|").join(", ") : k === "mechanic" ? v.replace(/_/g, " ") : v;
  return (
    <>
      <dt>{LABELS[k] ?? k.replace(/_/g, " ")}</dt>
      <dd data-changed={changed || undefined} title={changed ? "Replaced by an amendment" : undefined}>
        {value || <span className="muted">missing</span>}
      </dd>
    </>
  );
}
