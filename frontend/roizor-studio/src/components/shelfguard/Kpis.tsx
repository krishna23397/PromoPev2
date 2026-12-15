/*
 * KPIs: what the deals earned, what the shops delivered, and what the retailers took back. Read from /api/kpis
 * (shelfguard/kpis.py), which reads the same files and results the pipeline and the assistant read; nothing here
 * changes a finding. Every chart has its numbers written beside it and a table under it.
 */
import { BadgePercentIcon, CalendarIcon, GaugeIcon, HandCoinsIcon, IndianRupeeIcon, PackageIcon, StoreIcon, TrendingUpIcon } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { higher, lower, humanize, inrShort, num, sectionPath, useApi, type KpiDeal, type KpiRetailer, type KpiStore, type Kpis } from "@/lib/shelfguard";
import { BarChart, Bars, DataTable, ErrorBox, Kpi, Section, type Column } from "./parts";
import { KpisSkeleton } from "./Skeleton";

const p = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${v.toFixed(1)}%`);
const signed = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const median = (xs: number[]) => {
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};

export function KpisView() {
  const k = useApi<Kpis>("/api/kpis");
  if (k.error && !k.data) return <ErrorBox error={k.error} />;
  if (!k.data) return <KpisSkeleton />;
  const { headline: h, retailers, months, deals, weakest_stores: weakest } = k.data;

  // Median lift per kind of offer: which mechanic moves the most units
  const byMechanic = new Map<string, number[]>();
  for (const d of deals) if (d.lift_pct !== null) byMechanic.set(d.mechanic, [...(byMechanic.get(d.mechanic) ?? []), d.lift_pct]);
  const mechanics = [...byMechanic.entries()].map(([m, xs]) => ({ mechanic: m, lift: median(xs), deals: xs.length })).sort((a, b) => b.lift - a.lift);

  const dealRows = [...deals].sort((a, b) => (b.lift_pct ?? -Infinity) - (a.lift_pct ?? -Infinity));
  const falling = deals.filter((d) => d.lift_pct !== null && d.lift_pct < 0).length;

  const retailerCols: Column<KpiRetailer>[] = [
    { key: "retailer", label: "Retailer", render: (r) => `${r.retailer} (${r.retailer_id})` },
    { key: "lines", label: "Lines", num: true },
    { key: "deducted_inr", label: "Taken", num: true, render: (r) => inrShort(r.deducted_inr) },
    { key: "filed_inr", label: "Filed", num: true, render: (r) => inrShort(r.filed_inr) },
    { key: "analyst_inr", label: "With a person", num: true, render: (r) => inrShort(r.analyst_inr) },
    { key: "unearned_pct", label: "Unearned", num: true, render: (r) => p(r.unearned_pct) },
    { key: "compliance_pct", label: "Shops complied", num: true, render: (r) => p(r.compliance_pct) },
    { key: "oos_rate_pct", label: "Out of stock", num: true, render: (r) => p(r.oos_rate_pct) },
    { key: "median_lift_pct", label: "Median lift", num: true, render: (r) => signed(r.median_lift_pct) },
  ];
  const dealCols: Column<KpiDeal>[] = [
    { key: "agreement_id", label: "Deal" },
    { key: "retailer", label: "Retailer" },
    { key: "mechanic", label: "Offer", render: (d) => humanize(d.mechanic) },
    { key: "start", label: "Runs", render: (d) => `${d.start} → ${d.end}` },
    { key: "fee_inr", label: "Fee", num: true, render: (d) => inrShort(d.fee_inr) },
    { key: "before_per_week", label: "Units/wk before", num: true, render: (d) => (d.before_per_week === null ? <span className="muted">no weeks before</span> : num(d.before_per_week)) },
    { key: "during_per_week", label: "Units/wk during", num: true, render: (d) => (d.during_per_week === null ? "–" : num(d.during_per_week)) },
    { key: "lift_pct", label: "Lift", num: true, render: (d) => signed(d.lift_pct) },
    { key: "compliance_pct", label: "Shops complied", num: true, render: (d) => p(d.compliance_pct) },
  ];
  const storeCols: Column<KpiStore>[] = [
    { key: "store_id", label: "Shop" },
    { key: "retailer", label: "Retailer" },
    { key: "region", label: "Region", render: (s) => humanize(s.region || "–") },
    { key: "months_failed", label: "Months missed", num: true, render: (s) => `${s.months_failed} of ${s.months_checked}` },
    { key: "compliance_pct", label: "Complied", num: true, render: (s) => p(s.compliance_pct) },
    { key: "out_of_stock_months", label: "Missed for stock", num: true, render: (s) => (s.out_of_stock_months ? `${s.out_of_stock_months} months` : "–") },
  ];

  return (
    <>
      {!k.data.scored && <p className="small muted">No results yet: run the pipeline to see the money. Compliance and sales come from the data files.</p>}

      <div className="report__stats">
        <Kpi icon={IndianRupeeIcon} label="Taken by retailers" value={inrShort(h.deducted_inr)} note={`${num(h.lines)} deduction lines`} onClick={() => navigate(sectionPath("deductions"))} />
        <Kpi icon={HandCoinsIcon} label="Unearned" value={p(h.unearned_pct)} level={lower(h.unearned_pct, 10, 20)} criterion="10% or less on track, 20% or less watch" note={`${inrShort(h.filed_inr)} filed · ${inrShort(h.analyst_inr)} with a person`} onClick={() => navigate(sectionPath("disputes"))} />
        <Kpi icon={StoreIcon} label="Shops that complied" value={p(h.compliance_pct)} level={higher(h.compliance_pct, 95, 85)} criterion="95% or more on track, 85% or more watch" note={`${num(h.store_months)} shop-months checked against the visits`} onClick={() => navigate(sectionPath("visits"))} />
        <Kpi icon={PackageIcon} label="Out of stock" value={p(h.oos_rate_pct)} level={lower(h.oos_rate_pct, 5, 10)} criterion="5% of visits or less on track, 10% or less watch" note={`of ${num(h.visits)} store visits`} />
        <Kpi icon={TrendingUpIcon} label="Median sales lift" value={signed(h.median_lift_pct)} level={higher(h.median_lift_pct, 10, 0)} criterion="10% or more on track, any rise watch, a fall needs action" note={`${h.deals_with_lift} of ${h.deals} deals, against the ${k.data.baseline_weeks} weeks before`} />
      </div>

      <div className="sg-grid sg-grid--2">
        <Section title="Unearned deductions, by retailer" icon={HandCoinsIcon} aside={<span className="small muted">₹ not earned · % of what the retailer deducted</span>}>
          <Bars
            label="Unearned amount by retailer"
            items={[...retailers]
              .sort((a, b) => b.filed_inr + b.analyst_inr - (a.filed_inr + a.analyst_inr))
              .map((r) => ({ label: r.retailer, value: r.filed_inr + r.analyst_inr, display: `${inrShort(r.filed_inr + r.analyst_inr)} · ${p(r.unearned_pct)}`, level: lower(r.unearned_pct, 10, 20), hint: `${r.retailer}: took ${inrShort(r.deducted_inr)}, ${p(r.unearned_pct)} unearned` }))}
          />
        </Section>
        <Section title="Promotion compliance, by retailer" icon={StoreIcon} aside={<span className="small muted">% of store-months that kept the deal · % of visits out of stock</span>}>
          <Bars
            label="Compliance by retailer"
            items={[...retailers]
              .filter((r) => r.compliance_pct !== null)
              .sort((a, b) => (a.compliance_pct ?? 0) - (b.compliance_pct ?? 0))
              .map((r) => ({ label: r.retailer, value: r.compliance_pct ?? 0, display: `${p(r.compliance_pct)} · ${p(r.oos_rate_pct)}`, level: higher(r.compliance_pct, 95, 85), hint: `${r.retailer}: ${r.store_months} shop-months, out of stock on ${p(r.oos_rate_pct)} of visits` }))}
          />
        </Section>
      </div>

      <div className="sg-grid sg-grid--2">
        <Section title="Promotion compliance, by month" icon={CalendarIcon} aside={<span className="small muted">% of store-months that kept the deal</span>}>
          <BarChart rows={months} x="month" y="compliance_pct" label="Stores that kept the deal (%)" max={18} level={(v) => higher(v, 95, 85)} />
        </Section>
        <Section title="Sales uplift, by promotion type" icon={BadgePercentIcon} aside={<span className="small muted">median uplift against the weeks before · number of deals</span>}>
          <Bars
            label="Median sales lift by kind of offer"
            items={mechanics.map((m) => ({ label: humanize(m.mechanic), value: Math.max(0, m.lift), display: `${signed(m.lift)} · ${m.deals} deals`, level: higher(m.lift, 10, 0), hint: `${humanize(m.mechanic)}: median lift ${signed(m.lift)} over ${m.deals} deals` }))}
          />
          <p className="small muted sg-kpi-note">
            {`Units a week of the deal's products in the deal's shops, during the deal, against the ${k.data.baseline_weeks} weeks before it.`}
            {h.deals_without_baseline ? ` ${h.deals_without_baseline} deals began when the sales history begins, so they have no weeks before to compare.` : ""}
            {falling ? ` ${falling} deals sold less than before.` : ""}
          </p>
        </Section>
      </div>

      <Section title="Retailer scorecard" icon={GaugeIcon} aside={<span className="small muted">the figures behind the charts · click a retailer to see its deductions</span>}>
        <DataTable rows={retailers} columns={retailerCols} rowKey={(r) => r.retailer_id} onRow={(r) => navigate(`${sectionPath("deductions")}?q=${encodeURIComponent(r.retailer_id)}`)} flat label="KPIs by retailer" />
      </Section>

      <Section title="Sales uplift, by deal" icon={TrendingUpIcon} aside={<span className="small muted">highest uplift first · click a deal to see its terms</span>}>
        <DataTable rows={dealRows} columns={dealCols} rowKey={(d) => d.agreement_id} onRow={(d) => navigate(sectionPath("agreements", d.agreement_id))} flat label="Sales lift by deal" />
      </Section>

      <Section title="Stores that miss the deal most often" icon={StoreIcon} aside={<span className="small muted">months where store visits showed the promotion wasn't in place</span>}>
        <DataTable rows={weakest} columns={storeCols} rowKey={(s) => s.store_id} flat label="Shops that miss most often" />
      </Section>
    </>
  );
}
