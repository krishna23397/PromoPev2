/*
 * Store visits, checked against the till.
 * - The checks: a rep's note against his checkbox, a visit marked out of stock while the deal's products sold, and on
 *   price-cut deals the sale price against the list price (the agreements state no promo price), plus the data errors
 *   in visits.csv. Each count is a filter.
 * - Every flagged visit, with what the rep reported, what's wrong, the sales lines that show it (week|shop|product,
 *   as the evidence format cites a table without one id), and the deductions that rest on that deal and month.
 * - Deal products with no units in a week: the per-product view of stock the visits (one box per shop) can't give.
 * Read-only: the finding rules still decide from the visits alone.
 */
import { useCallback, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { Select } from "@/components/ui/select";
import { TextField } from "@/components/ui/text-field";
import { Icon } from "@/components/studio/Icon";
import { CircleAlertIcon, IndianRupeeIcon, PackageIcon, ReceiptIcon, SearchIcon, StoreIcon } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { lower, num, sectionPath, useApi, type FlaggedVisit, type VisitsReview } from "@/lib/shelfguard";
import { DataTable, ErrorBox, Kpi, Section } from "./parts";
import { SidePanel, neighbours } from "./SidePanel";
import { VisitsSkeleton } from "./Skeleton";

const TONE = { error: "danger", warn: "warning", info: "neutral" } as const;
/** The checks with a tile of their own, in the order a person reads them; the data errors share one */
const TILES = ["visit_notes_contradict", "oos_but_selling", "price_missed_discounted", "price_seen_full_price"];
const ERRORS = "errors";

const box = (v: string) => (v === "true" ? "Yes" : v === "false" ? "No" : v ? `"${v}"` : "–");

export function VisitsView({ id }: { id: string | null }) {
  const r = useApi<VisitsReview>("/api/visits");
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const data = r.data;
  const label = useMemo(() => Object.fromEntries((data?.checks ?? []).map((c) => [c.kind, c])), [data]);
  const errorKinds = useMemo(() => (data?.checks ?? []).filter((c) => c.severity === "error").map((c) => c.kind), [data]);
  const rows = useMemo(() => {
    const term = q.trim().toLowerCase();
    return (data?.visits ?? []).filter((v) => {
      const kinds = v.problems.map((p) => p.kind);
      const fits = !kind || (kind === ERRORS ? kinds.some((k) => errorKinds.includes(k)) : kinds.includes(kind));
      const hit = !term || [v.visit_id, v.store_id, v.agreement_id, v.rep_notes, ...v.deductions].some((x) => x.toLowerCase().includes(term));
      return fits && hit;
    });
  }, [data, kind, q, errorKinds]);
  const close = useCallback(() => navigate(sectionPath("visits")), []);
  if (r.error && !data) return <ErrorBox error={r.error} />;
  if (!data) return <VisitsSkeleton />;
  const t = data.totals;
  const errors = data.visits.filter((v) => v.problems.some((p) => errorKinds.includes(p.kind))).length;
  const pick = (k: string) => setKind(kind === k ? "" : k);
  const current = id ? data.visits.find((v) => v.visit_id === id) ?? null : null;
  const near = neighbours(rows, (v) => v.visit_id, id);

  return (
    <>
      <div className="report__stats">
        {TILES.map((k) => (
          <Kpi key={k} icon={k === "oos_but_selling" ? PackageIcon : k.startsWith("price") ? IndianRupeeIcon : StoreIcon} label={label[k]?.label ?? k} value={num(label[k]?.count ?? 0)} level={lower(label[k]?.count ?? 0, 0, Infinity)} criterion="none on track; any is worth a look" note={label[k]?.explain} active={kind === k} onClick={() => pick(k)} />
        ))}
        <Kpi icon={CircleAlertIcon} label="Visits with a data error" value={num(errors)} level={lower(errors, 0, 0)} criterion="none on track; any needs fixing at the source" note="Unknown shop, same id twice, a future date or an unreadable value" active={kind === ERRORS} onClick={() => pick(ERRORS)} />
      </div>

      <Section title="What sales data says about the visits" icon={IndianRupeeIcon} aside={<span className="small muted">{`${num(t.visits)} visits at ${num(t.stores_visited)} shops`}</span>}>
        <dl className="report__facts">
          <dt className="muted small">Price-cut weeks below list price</dt>
          <dd className="small">{`${num(t.price_cut_weeks.below_list)} of ${num(t.price_cut_weeks.below_list + t.price_cut_weeks.at_or_above_list)} (at or above list: ${num(t.price_cut_weeks.at_or_above_list)})`}</dd>
          <dt className="muted small">Deals that state a promo price</dt>
          <dd className="small">{t.deals_with_promo_price ? num(t.deals_with_promo_price) : "None: the agreements name the mechanic, not the price, so the list price in products.csv is the test"}</dd>
          <dt className="muted small">Visits marked out of stock</dt>
          <dd className="small">{`${num(t.out_of_stock_ticked)}; one box for the whole shop, while sales are per product`}</dd>
          <dt className="muted small">Deal product-weeks with no units</dt>
          <dd className="small">{num(t.zero_sales_weeks)}</dd>
        </dl>
        <p className="small muted" style={{ margin: 0 }}>
          A second look for people. The finding rules still decide compliance from the visits, as the statement sets; nothing here changes a finding or a filing.
        </p>
      </Section>

      <div className="sg-toolbar">
        <TextField size="sm" className="sg-toolbar__search" placeholder="Search V000412, S025, A009, D008 or the note" value={q} onChange={(e) => setQ(e.target.value)} prefix={<Icon icon={SearchIcon} size={14} />} clearable onClear={() => setQ("")} aria-label="Search visits" />
        <Select
          size="sm"
          className="sg-toolbar__case"
          aria-label="Check"
          value={kind}
          onChange={setKind}
          options={[
            { value: "", label: `Every flagged visit (${num(data.visits.length)})` },
            ...TILES.map((k) => ({ value: k, label: `${label[k]?.label ?? k} (${label[k]?.count ?? 0})` })),
            { value: ERRORS, label: `Data errors (${errors})` },
          ]}
        />
        <span className="small muted">{`${num(rows.length)} visits`}</span>
      </div>
      <div className="sg-list" data-stale={r.stale || undefined}>
        {rows.length ? (
          <DataTable<FlaggedVisit>
            flat
            label="Flagged visits"
            rows={rows}
            limit={5000}
            rowKey={(v) => `${v.visit_id}-${v.date}-${v.store_id}`}
            selected={current ? `${current.visit_id}-${current.date}-${current.store_id}` : null}
            onRow={(v) => navigate(sectionPath("visits", v.visit_id))}
            columns={[
              { key: "visit_id", label: "Visit", render: (v) => <b className="mono">{v.visit_id}</b> },
              { key: "store_id", label: "Shop", render: (v) => <span className="mono">{v.store_id}</span> },
              { key: "date", label: "Date", render: (v) => <span className="small sg-nowrap">{v.date}</span> },
              { key: "agreement_id", label: "Deal", render: (v) => (v.agreement_id ? <span className="mono small">{v.agreement_id}</span> : <span className="muted">–</span>) },
              { key: "problems", label: "What's wrong", render: (v) => <span className="small">{v.problems.map((p) => label[p.kind]?.label ?? p.kind).join(" · ")}</span> },
              { key: "rep_notes", label: "Rep's note", render: (v) => <span className="small muted sg-cell-clip">{v.rep_notes || "–"}</span> },
            ]}
          />
        ) : (
          <EmptyState icon={StoreIcon} title="No flagged visits here" text="Nothing matches the search and the check picked." />
        )}
      </div>
      <SidePanel
        open={!!id}
        onClose={close}
        title={id ? `Visit ${id}` : "Visit"}
        itemKey={id}
        position={near.index >= 0 ? `${num(near.index + 1)} of ${num(rows.length)}` : undefined}
        onPrev={near.prev ? () => navigate(sectionPath("visits", near.prev!.visit_id)) : undefined}
        onNext={near.next ? () => navigate(sectionPath("visits", near.next!.visit_id)) : undefined}
      >
        {current ? (
          <VisitDetail v={current} label={label} />
        ) : (
          <div className="sg-detail">
            <EmptyState icon={StoreIcon} title={`${id} has nothing flagged`} text="Only visits with a problem are listed here." />
          </div>
        )}
      </SidePanel>

      <Section title="Promoted products that sold nothing in a week" icon={PackageIcon} aside={<span className="small muted">{`${num(data.stock.length)} product-weeks`}</span>}>
        <p className="small muted" style={{ margin: 0 }}>
          Sales are per shop and product, so a week with no units is the per-product sign of a stock-out the shop's one out-of-stock box can't show. Negative units are a data error in sales_weekly.csv.
        </p>
        <DataTable
          label="Deal products with no units"
          rows={data.stock}
          rowKey={(s) => s.evidence.id}
          columns={[
            { key: "agreement_id", label: "Deal", render: (s) => <span className="mono">{s.agreement_id}</span> },
            { key: "store_id", label: "Shop", render: (s) => <span className="mono">{s.store_id}</span> },
            { key: "product_id", label: "Product", render: (s) => <span className="mono">{s.product_id}</span> },
            { key: "week", label: "Week" },
            { key: "units", label: "Units", num: true, render: (s) => <span className={s.units < 0 ? "sev-error" : undefined}>{num(s.units)}</span> },
            { key: "evidence", label: "Evidence", render: (s) => <span className="small mono">{`${s.evidence.source} ${s.evidence.id}`}</span> },
          ]}
        />
      </Section>
    </>
  );
}

function VisitDetail({ v, label }: { v: FlaggedVisit; label: Record<string, { label: string; explain: string; severity: "error" | "warn" | "info" }> }) {
  return (
    <article className="sg-detail" aria-labelledby="sg-v-title">
      <div className="sg-dhead">
        <div style={{ display: "grid", gap: 4 }}>
          <h2 id="sg-v-title">
            <span className="mono">{v.visit_id}</span>
          </h2>
          <span className="small muted">{`Shop ${v.store_id} · ${v.date} · rep ${v.rep_id || "–"} · ${v.agreement_id ? `deal ${v.agreement_id} (${v.mechanic.replace("_", " ")})` : "no deal running at this shop that day"}`}</span>
        </div>
      </div>

      <div>
        <h3 className="eyebrow">What the rep reported</h3>
        <dl className="report__facts">
          <dt className="muted small">Display in place</dt>
          <dd className="small">{box(v.display_present)}</dd>
          <dt className="muted small">Promo price seen</dt>
          <dd className="small">{box(v.promo_price_seen)}</dd>
          <dt className="muted small">Out of stock</dt>
          <dd className="small">{box(v.out_of_stock)}</dd>
          <dt className="muted small">Shelf share</dt>
          <dd className="small">{v.shelf_share_pct ? `${v.shelf_share_pct}%` : "–"}</dd>
          <dt className="muted small">Note</dt>
          <dd className="small">{v.rep_notes ? `"${v.rep_notes}"` : "–"}</dd>
        </dl>
      </div>

      <div style={{ display: "grid", gap: 8 }}>
        <h3 className="eyebrow">What doesn't add up</h3>
        {v.problems.map((p) => {
          const c = label[p.kind];
          return (
            <div key={p.kind} style={{ display: "grid", gap: 2 }}>
              <span className="label-row">
                <Badge tone={TONE[c?.severity ?? "info"]} dot>{c?.label ?? p.kind}</Badge>
                <span className="small muted">{p.detail}</span>
              </span>
              {c?.explain && <span className="small">{c.explain}</span>}
            </div>
          );
        })}
      </div>

      {v.evidence.length > 0 && (
        <div>
          <h3 className="eyebrow">Evidence from the till</h3>
          <DataTable
            label="Sales evidence"
            rows={v.evidence.map((e) => {
              const [week, store, product] = e.id.split("|");
              return { id: e.id, week, store, product, quote: e.quote ?? "" };
            })}
            rowKey={(e) => e.id}
            columns={[
              { key: "week", label: "Week" },
              { key: "store", label: "Shop", render: (e) => <span className="mono">{e.store}</span> },
              { key: "product", label: "Product", render: (e) => <span className="mono">{e.product}</span> },
              { key: "quote", label: "Sold", render: (e) => <span className="small">{e.quote}</span> },
            ]}
          />
          <p className="small muted" style={{ margin: "6px 0 0" }}>Cited as sales_weekly with week|shop|product.</p>
        </div>
      )}

      <div style={{ display: "grid", gap: 6 }}>
        <h3 className="eyebrow">Deductions on this deal and month</h3>
        {v.deductions.length ? (
          <span className="sg-chips">
            {v.deductions.map((d) => (
              <button key={d} type="button" className="sg-chip-link mono" onClick={() => navigate(sectionPath("deductions", d))}>
                <Icon icon={ReceiptIcon} size={13} />
                {d}
              </button>
            ))}
          </span>
        ) : (
          <span className="small muted">None in the last run.</span>
        )}
      </div>
    </article>
  );
}
