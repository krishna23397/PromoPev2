/*
 * Overview: what the last run recovered (KPI tiles that open their list), where the money is by
 * finding and by retailer, the run's nine steps with their time, and every case the data holds, one click from its lines.
 */
import { Badge } from "@/components/ui/badge";
import { HandCoinsIcon, InboxIcon, LayersIcon, PlayIcon, ReceiptIcon, ShieldAlertIcon, StoreIcon, CircleCheckIcon } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { STEPS, inr, inrShort, higher, lower, num, reasonLabel, sectionPath, useApi, type DeductionRow, type Overview } from "@/lib/shelfguard";
import { Bars, CountUp, ErrorBox, Kpi, Section, StatusIcon } from "./parts";
import { OverviewSkeleton, SkBars } from "./Skeleton";

export function OverviewView({ overview, error, retailers }: { overview: Overview | null; error: string; retailers: Record<string, string> }) {
  const all = useApi<DeductionRow[]>("/api/deductions");
  if (error && !overview) return <ErrorBox error={error} />;
  if (!overview) return <OverviewSkeleton />;
  const o = overview;
  const rows = all.data ?? [];

  // Each tile's level: the share of unearned lines filed without a person, the share of all lines a person must
  // decide or the gate held, and whether an earned line was ever filed
  const unearned = o.filed + o.analyst + o.review_data;
  const autoShare = unearned ? o.filed / unearned : undefined;
  const personShare = o.deductions ? o.analyst / o.deductions : undefined;
  const heldShare = o.deductions ? o.review_data / o.deductions : undefined;
  /** A finding's or a retailer's share of the money disputed: on track at 10% or less, watch up to 20% */
  const shareLevel = (v: number) => lower(o.filed_inr ? v / o.filed_inr : 0, 0.1, 0.2);
  const shareHint = (v: number) => `${o.filed_inr ? ((v / o.filed_inr) * 100).toFixed(1) : "0"}% of the money disputed`;

  /** What the lines the gate held were for: the overview doesn't carry it, the lines do */
  const heldInr = rows.reduce((t, r) => (r.route === "review_data" ? t + r.amount : t), 0);
  const byReason = new Map<string, number>();
  const byRetailer = new Map<string, { filed: number; person: number }>();
  for (const r of rows) {
    if (r.route === "auto_filed") byReason.set(r.reason, (byReason.get(r.reason) ?? 0) + r.disputable_amount);
    const x = byRetailer.get(r.retailer_id) ?? { filed: 0, person: 0 };
    if (r.route === "auto_filed") x.filed += r.disputable_amount;
    if (r.route === "analyst" || r.route === "review_data") x.person += 1;
    byRetailer.set(r.retailer_id, x);
  }
  const groups = [...new Set(o.cases.map((c) => c.group).filter(Boolean))];
  const steps = o.run?.steps ?? [];

  return (
    <>
      {!o.scored && <p className="small muted">This folder has no answer key, so the run isn't scored.</p>}

      <div className="report__stats">
        <Kpi icon={HandCoinsIcon} label="Filed automatically" value={num(o.filed)} note={`${inrShort(o.filed_inr)} disputed`} level={higher(autoShare, 0.8, 0.6)} criterion="share of unearned lines filed without a person: 80% or more on track, 60% or more watch" onClick={() => navigate(sectionPath("disputes"))} />
        <Kpi icon={InboxIcon} label="Needs a person" value={num(o.analyst)} note={`${inrShort(o.analyst_inr)} taken`} level={lower(personShare, 0.05, 0.15)} criterion="share of all lines: 5% or less on track, 15% or less watch" onClick={() => navigate(sectionPath("analyst"))} />
        <Kpi icon={ShieldAlertIcon} label="Review data" value={num(o.review_data)} level={lower(heldShare, 0, 0.05)} criterion="share of all lines held: none on track, 5% or less watch" note={o.config.data_quality_gate ? (all.data ? `${inrShort(heldInr)} held` : "Held by the gate") : "Gate is off"} onClick={() => navigate(sectionPath("review-data"))} />
        <Kpi icon={CircleCheckIcon} label="Earned, left alone" value={num(o.valid)} note={`${inrShort(o.valid_inr)} rightly taken`} level={o.score ? (o.score.valid_filed === 0 ? "ok" : "act") : undefined} criterion="no earned line may be filed" onClick={() => navigate(`${sectionPath("deductions")}?case=valid`)} />
      </div>

      <div className="sg-grid sg-grid--2">
        <Section title="Money disputed, by reason" icon={ReceiptIcon} aside={<span className="small muted">Total disputed: <CountUp text={inr(o.filed_inr)} /></span>}>
          {all.error ? (
            <ErrorBox error={all.error} />
          ) : !all.data ? (
            <SkBars n={5} />
          ) : (
            <Bars
              label="Disputed amount by finding"
              items={[...byReason.entries()].sort((a, b) => b[1] - a[1]).map(([reason, v]) => ({ label: reasonLabel(reason), value: v, display: inrShort(v), level: shareLevel(v), hint: `${reasonLabel(reason)}: ${shareHint(v)}`, onClick: () => navigate(`${sectionPath("disputes")}?case=filed_${reason}`) }))}
            />
          )}
        </Section>
        <Section title="Money disputed, by retailer" icon={StoreIcon} aside={<span className="small muted">₹ disputed · lines waiting for a person</span>}>
          <Bars
            label="Disputed amount by retailer"
            items={[...byRetailer.entries()]
              .sort((a, b) => b[1].filed - a[1].filed)
              .map(([id, v]) => ({ label: retailers[id] ? `${retailers[id]} (${id})` : id, value: v.filed, display: `${inrShort(v.filed)} · ${v.person}`, level: shareLevel(v.filed), hint: `${shareHint(v.filed)} · ${v.person} lines need a person` }))}
          />
        </Section>
      </div>

      <div className="sg-grid sg-grid--wide">
        <Section
          title="Last run"
          icon={PlayIcon}
          aside={
            steps.length ? (
              <span className="small muted">{`${steps.filter((x) => x.status === "ok").length} of ${STEPS.length} steps · ${steps.reduce((t, x) => t + x.seconds, 0).toFixed(1)} s`}</span>
            ) : undefined
          }
        >
          {steps.length ? (
            <ol className="sg-runsteps" aria-label="The run's steps">
              {STEPS.map((st, i) => {
                const got = steps.find((x) => x.step_id === st.id);
                return (
                  <li key={st.id} data-state={got?.status === "ok" ? "done" : got ? "failed" : "skip"}>
                    <StatusIcon status={got?.status ?? "skip"} />
                    <span className="sg-runsteps__n">{i + 1}</span>
                    <span className="sg-runsteps__name" title={st.name}>{st.name}</span>
                    <span className="sg-runsteps__time">{got ? `${got.seconds.toFixed(2)} s` : "not run"}</span>
                  </li>
                );
              })}
            </ol>
          ) : (
            <p className="muted small" style={{ margin: 0 }}>
              {`The figures are from the results written ${(o as Overview & { results_at?: string }).results_at ?? "earlier"}. Press Run again to watch each of the nine blocks run.`}
            </p>
          )}
          <ul className="sg-runmeta small muted" aria-label="What the run read and how it was set">
            {o.run && <li>{`${o.run.model} · ${num(o.run.model_calls)} model calls · $${o.run.cost_usd.toFixed(4)}`}</li>}
            <li>{`${num(o.deductions)} deductions · ${num(o.visits)} visits · ${num(o.sales)} sales rows · ${num(o.agreements)} agreement files`}</li>
            <li>{`Auto-file limit ${inr(o.limit)} · ${o.config.method === "agent" ? "rules + agent brief" : "rules only"} · ${o.config.match_method} matching`}</li>
          </ul>
        </Section>
        <Section title="Browse deductions by case" icon={LayersIcon}>
          {groups
            .filter((g) => !["Filed automatically", "Needs a person", "Left alone"].includes(g))
            .map((g) => (
              <div key={g} style={{ display: "grid", gap: 6 }}>
                <span className="sg-h3">{g}</span>
                <div className="sg-chips">
                  {o.cases
                    .filter((c) => c.group === g)
                    .map((c) => (
                      <button key={c.key} type="button" className="sg-chip-btn" disabled={!c.count} onClick={() => navigate(`${sectionPath("deductions")}?case=${encodeURIComponent(c.key)}`)}>
                        <Badge tone={c.key === "missed" && c.count ? "danger" : c.count ? "purple" : "neutral"}>{`${c.title} · ${c.count}`}</Badge>
                      </button>
                    ))}
                </div>
              </div>
            ))}
        </Section>
      </div>
    </>
  );
}

