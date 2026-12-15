/*
 * Agreements: every deal on the left with its amendments under it, the chosen one on the right – the signed sentence,
 * its terms block (with what each amendment changed), the deductions that cite it, and any data-quality issue on it.
 */
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { TextField } from "@/components/ui/text-field";
import { Icon } from "@/components/studio/Icon";
import { DatabaseZapIcon, FileTextIcon, ScrollTextIcon, SearchIcon } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { findingLabel, inr, num, sectionPath, useApi, type AgreementDetail, type AgreementSummary, type Quality } from "@/lib/shelfguard";
import { DataTable, ErrorBox, RouteBadge } from "./parts";
import { SkDetail, SkList, Skeleton } from "./Skeleton";

export function AgreementsView({ id }: { id: string | null }) {
  const list = useApi<AgreementSummary[]>("/api/agreements");
  const [q, setQ] = useState("");
  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (list.data ?? []).filter((a) => !t || [a.agreement_id, a.retailer, a.retailer_id, a.promo_code, a.mechanic].some((v) => v.toLowerCase().includes(t)));
  }, [list.data, q]);
  const current = id ?? list.data?.[0]?.agreement_id ?? null;
  const [doc, setDoc] = useState<string | null>(null);

  return (
    <div className="sg-split sg-split--narrow">
      <div className="sg-pane" style={{ maxHeight: "calc(100vh - 150px)" }}>
        <div className="sg-pane__head">
          <TextField size="sm" placeholder="A003, MoreMart, PC-1003" value={q} onChange={(e) => setQ(e.target.value)} prefix={<Icon icon={SearchIcon} size={14} />} clearable onClear={() => setQ("")} aria-label="Search agreements" />
          <span className="small muted">{list.data ? `${shown.length} agreements` : ""}</span>
        </div>
        <div className="sg-pane__list">
          {list.error && <ErrorBox error={list.error} />}
          {!list.data && !list.error && <Skeleton what="Reading the agreements"><SkList n={10} /></Skeleton>}
          <ul className="sg-picks" aria-label="Agreements">
            {shown.map((a) => (
              <li key={a.agreement_id}>
                <button
                  type="button"
                  className="sg-pick"
                  aria-current={current === a.agreement_id && !doc ? "true" : undefined}
                  onClick={() => {
                    setDoc(null);
                    navigate(sectionPath("agreements", a.agreement_id));
                  }}
                >
                  <span className="sg-pick__main">
                    <span>{a.agreement_id}</span>
                    <span className="sg-pick__sub">{a.has_base ? `${a.retailer || a.retailer_id} · ${a.mechanic.replace(/_/g, " ")}` : "amendment only: no base deal"}</span>
                  </span>
                  {a.deductions > 0 && <Badge tone="neutral">{a.deductions}</Badge>}
                </button>
                {a.files.slice(a.has_base ? 1 : 0).map((f) => (
                  <button
                    key={f}
                    type="button"
                    className="sg-pick sg-pick--child"
                    aria-current={current === a.agreement_id && doc === f ? "true" : undefined}
                    onClick={() => {
                      setDoc(f);
                      navigate(sectionPath("agreements", a.agreement_id));
                    }}
                  >
                    {`↳ amendment ${f.split("_amend_")[1] ?? ""}`}
                  </button>
                ))}
              </li>
            ))}
          </ul>
        </div>
      </div>
      {current ? <AgreementDoc id={current} focus={doc} /> : <div className="sg-detail"><EmptyState icon={ScrollTextIcon} title="No agreements in this data" /></div>}
    </div>
  );
}

function AgreementDoc({ id, focus }: { id: string; focus: string | null }) {
  const d = useApi<AgreementDetail>(`/api/agreements/${encodeURIComponent(id)}`);
  const quality = useApi<Quality>("/api/quality");
  if (d.error) return <div className="sg-detail"><ErrorBox error={d.error} /></div>;
  if (!d.data) return <SkDetail what={`Opening ${id}`} />;
  const a = d.data;
  const issues = (quality.data?.issues ?? []).filter((i) => i.agreement_ids.split("|").includes(id) || i.id === id || i.id.startsWith(`${id}_amend_`));
  // What each amendment changed: its own terms, less the ids
  const changed = new Set(a.documents.slice(1).flatMap((x) => Object.keys(x.terms).filter((k) => k !== "agreement_id" && k !== "amendment")));
  const docs = focus ? [...a.documents.filter((x) => x.file === focus), ...a.documents.filter((x) => x.file !== focus)] : a.documents;
  return (
    <article className="sg-detail" aria-labelledby="sg-a-title">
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
