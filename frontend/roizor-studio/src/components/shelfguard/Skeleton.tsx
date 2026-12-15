/*
 * Skeleton loaders: grey placeholders in the shape of each page, shown while its data loads. They are built from the
 * same cards and grids as the pages (affectUI's Card, report__stats, sg-grid, sg-split, sg-detail), so nothing jumps
 * when the real content arrives. Screen readers hear one line, "Loading …", and none of the placeholders.
 */
import type { ReactNode } from "react";

import { Card, CardContent, CardHeader } from "@/components/ui/card";

/** Varied widths, so rows of placeholders look like text rather than a grid */
const W = [92, 74, 58, 81, 66, 47, 70, 55, 86, 62];
const w = (i: number, offset = 0) => `${W[(i + offset) % W.length]}%`;
const times = (n: number) => Array.from({ length: n }, (_, i) => i);

/** One grey placeholder bar, with a slow shimmer (none when reduced motion is asked for) */
export function Sk({ width = "100%", height = 12, round, className }: { width?: number | string; height?: number; round?: number; className?: string }) {
  return <span className={className ? `sg-sk ${className}` : "sg-sk"} style={{ width, height, borderRadius: round }} />;
}

/** A page's placeholders: one status line for screen readers, the shapes hidden from them */
export function Skeleton({ what, children, className }: { what: string; children: ReactNode; className?: string }) {
  return (
    <div className={className ? `sg-skel ${className}` : "sg-skel"} role="status" aria-busy="true">
      <span className="sr-only">{`${what}…`}</span>
      <div className="sg-skel__body" aria-hidden>
        {children}
      </div>
    </div>
  );
}

/* ---------- Parts ---------- */

/** A row of KPI tiles, as Kpi draws them: the icon tile and label, the figure, the note */
export function SkKpis({ n = 4 }: { n?: number }) {
  return (
    <div className="report__stats">
      {times(n).map((i) => (
        <Card key={i} className="report__stat">
          <CardHeader
            className="report__kpi-head"
            title={
              <span className="report__kpi-title">
                <Sk width={28} height={28} round={8} />
                <Sk width={w(i, 3)} height={12} className="sg-sk--label" />
              </span>
            }
          />
          <CardContent className="report__stat-body">
            <Sk width={`${40 + (i % 3) * 12}%`} height={26} />
            <Sk width={w(i, 5)} height={10} />
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

/** A Section card: the icon tile and title, then its body */
export function SkSection({ children, title = 160, className }: { children: ReactNode; title?: number; className?: string }) {
  return (
    <Card className={`sg-card ${className ?? ""}`}>
      <CardHeader
        title={
          <span className="label-row">
            <Sk width={28} height={28} round={8} />
            <Sk width={title} height={14} />
          </span>
        }
      />
      <CardContent className="sg-card-body">{children}</CardContent>
    </Card>
  );
}

/** A bar list: a label, its bar and its figure on each row */
export function SkBars({ n = 5 }: { n?: number }) {
  return (
    <div className="sg-sk-bars">
      {times(n).map((i) => (
        <div key={i} className="sg-sk-bars__row">
          <Sk width={w(i, 2)} />
          <Sk width={`${90 - i * (60 / n)}%`} height={10} />
          <Sk width={36} />
        </div>
      ))}
    </div>
  );
}

/** Lines of text, or a list of steps */
export function SkLines({ n = 4, height = 12 }: { n?: number; height?: number }) {
  return (
    <div className="sg-sk-lines">
      {times(n).map((i) => (
        <Sk key={i} width={w(i)} height={height} />
      ))}
    </div>
  );
}

/** A table: a header row, then rows of cells */
export function SkTable({ rows = 6, cols = 4 }: { rows?: number; cols?: number }) {
  return (
    <div className="sg-sk-table" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
      {times(cols).map((c) => (
        <Sk key={`h${c}`} width="50%" height={10} className="sg-sk--head" />
      ))}
      {times(rows).flatMap((r) => times(cols).map((c) => <Sk key={`${r}-${c}`} width={w(r + c, c)} />))}
    </div>
  );
}

/** Chips in a row */
export function SkChips({ n = 6 }: { n?: number }) {
  return (
    <div className="sg-sk-chips">
      {times(n).map((i) => (
        <Sk key={i} width={60 + ((i * 23) % 50)} height={24} round={999} />
      ))}
    </div>
  );
}

/** A settings form: a label over each field */
export function SkForm({ n = 6 }: { n?: number }) {
  return (
    <div className="sg-form">
      {times(n).map((i) => (
        <div key={i} className="sg-sk-field">
          <Sk width={w(i, 4)} height={10} />
          <Sk height={32} round={8} />
        </div>
      ))}
    </div>
  );
}

/** A list of picks: a bold first line and a quieter second line */
export function SkList({ n = 8 }: { n?: number }) {
  return (
    <div className="sg-sk-list">
      {times(n).map((i) => (
        <div key={i} className="sg-sk-list__row">
          <Sk width={w(i, 1)} height={12} />
          <Sk width={w(i, 6)} height={10} />
        </div>
      ))}
    </div>
  );
}

/** The detail beside a list: its heading, a figure, chips, then blocks of text */
export function SkDetail({ what }: { what: string }) {
  return (
    <Skeleton what={what} className="sg-detail">
      <div className="sg-sk-lines">
        <Sk width="38%" height={20} />
        <Sk width="24%" height={28} />
      </div>
      <SkChips n={4} />
      <SkLines n={3} />
      <SkLines n={4} />
    </Skeleton>
  );
}

/** The list pane beside a detail: its search row, then the picks */
export function SkPane({ rows = 9 }: { rows?: number }) {
  return (
    <div className="sg-pane">
      <div className="sg-pane__head">
        <Sk height={32} round={8} />
      </div>
      <div className="sg-pane__list">
        <SkList n={rows} />
      </div>
    </div>
  );
}

/* ---------- One per page, in the page's own layout ---------- */

export function OverviewSkeleton() {
  return (
    <Skeleton what="Reading the last run">
      <SkKpis n={4} />
      <div className="sg-grid sg-grid--2">
        <SkSection><SkBars n={5} /></SkSection>
        <SkSection><SkBars n={5} /></SkSection>
      </div>
      <div className="sg-grid sg-grid--wide">
        <SkSection><SkLines n={9} height={14} /></SkSection>
        <SkSection><SkChips n={8} /></SkSection>
      </div>
    </Skeleton>
  );
}

export function KpisSkeleton() {
  return (
    <Skeleton what="Working out the KPIs">
      <SkKpis n={5} />
      <div className="sg-grid sg-grid--2">
        <SkSection><SkBars n={5} /></SkSection>
        <SkSection><SkBars n={5} /></SkSection>
      </div>
      <div className="sg-grid sg-grid--2">
        <SkSection><SkBars n={6} /></SkSection>
        <SkSection><SkBars n={4} /></SkSection>
      </div>
      <SkSection title={100}><SkTable rows={5} cols={6} /></SkSection>
    </Skeleton>
  );
}

export function QualitySkeleton() {
  return (
    <Skeleton what="Scanning the files">
      <SkSection title={200}><SkLines n={2} /></SkSection>
      <SkKpis n={4} />
      <div className="sg-grid sg-grid--wide">
        <SkSection><SkTable rows={5} cols={4} /></SkSection>
        <SkSection><SkBars n={5} /></SkSection>
      </div>
      <SkSection title={120}><SkTable rows={6} cols={5} /></SkSection>
    </Skeleton>
  );
}

export function RulesSkeleton() {
  return (
    <Skeleton what="Reading usecase/rules.yaml">
      <SkSection title={90}><SkForm n={3} /></SkSection>
      <div className="sg-grid sg-grid--2">
        {[0, 1, 2, 3].map((i) => (
          <SkSection key={i} title={130}><SkForm n={2} /></SkSection>
        ))}
      </div>
    </Skeleton>
  );
}

export function VisitsSkeleton() {
  return (
    <Skeleton what="Reading the visits and the till">
      <SkKpis n={4} />
      <SkSection title={150}><SkLines n={3} /></SkSection>
      <div className="sg-split">
        <SkPane />
        <div className="sg-detail"><SkLines n={8} /></div>
      </div>
    </Skeleton>
  );
}

export function RunSkeleton() {
  return (
    <Skeleton what="Reading the settings">
      <SkSection title={120}><SkForm n={7} /></SkSection>
      <SkSection title={100}><SkLines n={9} height={14} /></SkSection>
    </Skeleton>
  );
}

export function ResearchSkeleton() {
  return (
    <Skeleton what="Reading research/benchmark.json">
      <SkKpis n={4} />
      <SkSection title={200}><SkTable rows={5} cols={6} /></SkSection>
      <div className="sg-grid sg-grid--2">
        <SkSection><SkLines n={5} /></SkSection>
        <SkSection><SkLines n={5} /></SkSection>
      </div>
    </Skeleton>
  );
}

export function MetricsSkeleton() {
  return (
    <Skeleton what="Reading the assistant's metrics">
      <SkKpis n={4} />
      <div className="sg-grid sg-grid--wide">
        <SkSection title={90}><SkBars n={5} /></SkSection>
        <SkSection title={90}><SkChips n={4} /></SkSection>
      </div>
      <SkSection title={120}><SkTable rows={6} cols={5} /></SkSection>
    </Skeleton>
  );
}

/** The connectors card's rows on Configure */
export function ConnectorsSkeleton() {
  return (
    <Skeleton what="Reading the connectors">
      <SkSection title={110}><SkList n={3} /></SkSection>
    </Skeleton>
  );
}
