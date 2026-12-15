/*
 * The parts every ShelfGuard page is built from, on top of affectUI's Card, Badge and Spinner: a KPI tile, a list of
 * bars, a bar chart and a scatter (one series each, in the brand purple, with a hover title on every mark and the
 * table beside them as the text view), a table, and the error state (the loading states are in Skeleton.tsx).
 */
import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Icon } from "@/components/studio/Icon";
import { TileIcon } from "@/components/studio/Dashboard";
import { AlertIcon, CircleCheckIcon, CircleXIcon, SkipIcon, type IconData } from "@/lib/icons";
import { useCountUp } from "@/lib/useCountUp";
import { LEVEL_LABEL, ROUTE_LABEL, ROUTE_TONE, columnLabel, finishedAt, humanize, type AlreadyFinished, type Level } from "@/lib/shelfguard";

/** The run asked for already finished with the same inputs, so it wasn't run again: says so, and offers to run it anyway */
export function AlreadyDone({ already, onForce, busy }: { already: AlreadyFinished; onForce?: () => void; busy?: boolean }) {
  const cost = already.cost_usd ? ` That run cost $${already.cost_usd.toFixed(4)}.` : "";
  return (
    <div className="sg-done" role="status">
      <p>
        <strong>{`Already finished at ${finishedAt(already.finished_at)}.`}</strong>
        {` Same data, settings, rules, code and models as the run on screen, so it wasn't run again and no model tokens were used; the results shown are that run's.${cost}`}
      </p>
      {onForce && (
        <Button variant="secondary" size="sm" onClick={onForce} disabled={busy} title="Repeated model answers come from the cache at $0; only changed requests are paid for">
          Run anyway
        </Button>
      )}
    </div>
  );
}

export function Section({ title, icon, aside, children, className }: { title: ReactNode; icon?: IconData; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <Card className={`sg-card ${className ?? ""}`}>
      <CardHeader title={<span className="label-row">{icon && <TileIcon icon={icon} />}{title}</span>} action={aside} titleAs="h2" />
      <CardContent className="sg-card-body">{children}</CardContent>
    </Card>
  );
}

/** A stat card, as on the Studio's Report: the label on its icon tile, the figure, a note. With onClick the whole card
 *  is the button (its title's button covers the card) */
/** A figure that counts up to its value (every number in it, in its own format) */
export function CountUp({ text, delay }: { text: string | number; delay?: number }) {
  return <>{useCountUp(String(text), { delay })}</>;
}

const LEVEL_ICON: Record<Level, IconData> = { ok: CircleCheckIcon, watch: AlertIcon, act: CircleXIcon };

/** A figure in its level's colour, with the level's icon; the hover names the level and its criterion */
export function Leveled({ level, criterion, children }: { level?: Level; criterion?: string; children: ReactNode }) {
  if (!level) return <>{children}</>;
  return (
    <span className="sg-level" data-level={level} title={`${LEVEL_LABEL[level]}${criterion ? `: ${criterion}` : ""}`}>
      {children}
      <span className="sg-level__icon" role="img" aria-label={LEVEL_LABEL[level]}>
        <Icon icon={LEVEL_ICON[level]} size={16} />
      </span>
    </span>
  );
}

export function Kpi({ label, value, note, icon, onClick, active, level, criterion }: { label: string; value: ReactNode; note?: ReactNode; icon?: IconData; onClick?: () => void; active?: boolean; level?: Level; criterion?: string }) {
  return (
    <Card className="report__stat" interactive={!!onClick} selected={active}>
      <CardHeader
        titleAs="h3"
        className="report__kpi-head"
        title={
          <span className="report__kpi-title">
            {icon && <TileIcon icon={icon} active={active} />}
            {onClick ? (
              <button type="button" className="report__kpi-tab" onClick={onClick}>
                {label}
              </button>
            ) : (
              label
            )}
          </span>
        }
      />
      <CardContent className="report__stat-body">
        <span className="report__stat-value">
          <Leveled level={level} criterion={criterion}>{typeof value === "string" || typeof value === "number" ? <CountUp text={value} /> : value}</Leveled>
        </span>
        {note && <span className="report__stat-delta small muted">{note}</span>}
      </CardContent>
    </Card>
  );
}

export function RouteBadge({ route }: { route: string }) {
  return (
    <Badge tone={ROUTE_TONE[route] ?? "neutral"} dot>
      {ROUTE_LABEL[route] ?? route}
    </Badge>
  );
}

export function ErrorBox({ error }: { error: string }) {
  return (
    <div className="sg-error" role="alert">
      {error}
    </div>
  );
}

export type BarItem = { label: string; value: number; display?: string; tone?: "ok" | "err" | "gold"; level?: Level; onClick?: () => void; hint?: string };

/** A top list, as on the Studio's Report: each bar relative to the largest, its value written out (never colour
 *  alone). A row with onClick is a button across the row */
export function Bars({ items, label }: { items: BarItem[]; label: string }) {
  const max = Math.max(1e-9, ...items.map((i) => i.value));
  return (
    <ul className="report__bars sg-bars" aria-label={label}>
      {items.map((i, row) => {
        // Each row grows in a moment after the one above, and its figure counts up with it
        const delay = row * 60;
        const inner = (
          <>
            <span className="report__bar-label" title={`${i.hint ?? i.label}${i.level ? ` · ${LEVEL_LABEL[i.level]}` : ""}`}>{i.label}</span>
            <span className="report__bar-track" aria-hidden>
              <span className="report__bar" data-tone={i.tone} data-level={i.level} style={{ width: `${i.value > 0 ? Math.max(2, (i.value / max) * 100) : 0}%`, animationDelay: `${delay}ms` }} />
            </span>
            <span className="report__bar-value small" data-level={i.level}>
              <CountUp text={i.display ?? i.value} delay={delay} />
            </span>
          </>
        );
        return i.onClick ? (
          <li key={i.label} className="sg-bars__item">
            <button type="button" className="report__bar-row sg-bars__button" onClick={i.onClick}>
              {inner}
            </button>
          </li>
        ) : (
          <li key={i.label} className="report__bar-row">
            {inner}
          </li>
        );
      })}
    </ul>
  );
}

const fmtNum = (v: number) => (Math.abs(v) >= 1000 ? new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(v) : Number.isInteger(v) ? String(v) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2));
const n = (v: unknown) => (typeof v === "number" ? v : Number(v) || 0);

/** Vertical bars, one series: 4px rounded tops on the baseline, a value over each bar, a title on hover */
export function BarChart({ rows, x, y, label, max = 14, level }: { rows: Record<string, unknown>[]; x: string; y: string; label?: string; max?: number; level?: (v: number, row: Record<string, unknown>) => Level | undefined }) {
  const data = rows.filter((r) => r[y] !== null && r[y] !== undefined && !Number.isNaN(Number(r[y]))).slice(0, max);
  if (!data.length) return null;
  const W = 640, H = 236, L = 8, B = 40, T = 40;
  const top = Math.max(1e-9, ...data.map((r) => n(r[y])));
  const bw = (W - L) / data.length;
  const barW = Math.min(46, Math.max(6, bw - 10));
  /** As many characters as the bar's slot holds (about 6.5px each at 11px) */
  const fit = Math.max(4, Math.floor((bw - 6) / 6.5));
  return (
    <svg className="sg-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label ?? humanize(y)} by ${humanize(x)}`}>
      <line className="sg-chart__axis" x1={L} x2={W} y1={H - B} y2={H - B} />
      {data.map((r, i) => {
        const h = Math.max(1, (n(r[y]) / top) * (H - B - T));
        const cx = L + i * bw + bw / 2;
        const name = String(r[x] ?? "");
        const lv = level?.(n(r[y]), r);
        return (
          <g key={`${name}-${i}`}>
            <title>{`${name}: ${fmtNum(n(r[y]))}${lv ? ` · ${LEVEL_LABEL[lv]}` : ""}`}</title>
            <rect className="sg-chart__hit" x={cx - bw / 2} y={T - 10} width={bw} height={H - B - T + 10} />
            <path className="sg-chart__bar" data-level={lv} style={{ animationDelay: `${i * 50}ms` }} d={`M${cx - barW / 2},${H - B} v${-(h - 4)} q0,-4 4,-4 h${barW - 8} q4,0 4,4 v${h - 4} z`} />
            <text className="sg-chart__value" x={cx} y={H - B - h - 6} textAnchor="middle" style={{ animationDelay: `${i * 50}ms` }}>
              <CountUp text={fmtNum(n(r[y]))} delay={i * 50} />
            </text>
            <text x={cx} y={H - B + 16} textAnchor="middle">{name.length > fit ? `${name.slice(0, fit - 1)}…` : name}</text>
          </g>
        );
      })}
      <text x={L} y={12}>{label ?? humanize(y)}</text>
    </svg>
  );
}

/** A scatter, one series: ≥ 8px markers with a surface ring, a title on hover naming the point */
export function Scatter({ rows, x, y, id }: { rows: Record<string, unknown>[]; x: string; y: string; id?: string }) {
  if (!rows.length) return null;
  const W = 640, H = 260, L = 56, B = 40, T = 12, R = 12;
  const xs = rows.map((r) => n(r[x]));
  const ys = rows.map((r) => n(r[y]));
  const mx = Math.max(1, ...xs);
  const my = Math.max(1, ...ys);
  const px = (v: number) => L + (v / mx) * (W - L - R);
  const py = (v: number) => H - B - (v / my) * (H - B - T);
  const ticks = [0, 0.5, 1];
  return (
    <svg className="sg-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${humanize(y)} against ${humanize(x)}`}>
      {ticks.map((t) => (
        <g key={t}>
          <line className="sg-chart__grid" x1={L} x2={W - R} y1={py(t * my)} y2={py(t * my)} />
          <text x={L - 6} y={py(t * my) + 4} textAnchor="end">{fmtNum(t * my)}</text>
          <text x={px(t * mx)} y={H - B + 16} textAnchor="middle">{fmtNum(t * mx)}</text>
        </g>
      ))}
      <line className="sg-chart__axis" x1={L} x2={W - R} y1={H - B} y2={H - B} />
      {rows.map((r, i) => (
        <circle key={i} className="sg-chart__dot" cx={px(xs[i])} cy={py(ys[i])} r={4.5} style={{ animationDelay: `${Math.min(i, 40) * 15}ms` }}>
          <title>{`${id ? `${String(r[id] ?? "")}: ` : ""}${fmtNum(xs[i])} ${humanize(x).toLowerCase()}, ${fmtNum(ys[i])} ${humanize(y).toLowerCase()}`}</title>
        </circle>
      ))}
      <text x={(L + W) / 2} y={H - 6} textAnchor="middle">{humanize(x)} →</text>
      <text x={12} y={(H - B) / 2} textAnchor="middle" transform={`rotate(-90 12 ${(H - B) / 2})`}>{humanize(y)} →</text>
    </svg>
  );
}

const cell = (v: unknown): ReactNode => {
  if (v === null || v === undefined || v === "") return <span className="muted">–</span>;
  if (typeof v === "number") return fmtNum(v);
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
};

export type Column<R> = { key: string; label: string; num?: boolean; render?: (row: R) => ReactNode; width?: string };

/** A table. Columns default to every key of the first row; a row is clickable when onRow is given */
export function DataTable<R extends Record<string, unknown>>({ rows, columns, onRow, selected, rowKey, limit = 500, flat, label }: {
  rows: R[];
  columns?: Column<R>[];
  onRow?: (row: R) => void;
  selected?: string | null;
  rowKey?: (row: R) => string;
  limit?: number;
  flat?: boolean;
  label?: string;
}) {
  if (!rows.length) return <p className="muted small sg-none">Nothing to show.</p>;
  const cols: Column<R>[] = columns ?? Object.keys(rows[0]).map((k) => ({ key: k, label: columnLabel(k), num: typeof rows[0][k] === "number" }));
  return (
    <div className="sg-tablewrap" data-flat={flat || undefined}>
      <table className="sg-table" aria-label={label}>
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c.key} className={c.num ? "num" : undefined} style={c.width ? { width: c.width } : undefined}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, limit).map((r, i) => {
            const key = rowKey ? rowKey(r) : String(i);
            return (
              <tr
                key={key}
                data-click={onRow ? "" : undefined}
                aria-selected={selected != null ? selected === key : undefined}
                onClick={onRow ? () => onRow(r) : undefined}
                tabIndex={onRow ? 0 : undefined}
                onKeyDown={onRow ? (e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onRow(r)) : undefined}
              >
                {cols.map((c) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {c.render ? c.render(r) : cell(r[c.key])}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
      {rows.length > limit && <p className="muted small" style={{ padding: "8px 12px" }}>{`Showing ${limit} of ${rows.length}.`}</p>}
    </div>
  );
}

export function StatusIcon({ status }: { status: string }) {
  return status === "pass" || status === "ok" ? (
    <span className="runs__ok" aria-label="passed"><Icon icon={CircleCheckIcon} size={16} /></span>
  ) : status === "fail" || status === "failed" ? (
    <span className="runs__err" aria-label="failed"><Icon icon={CircleXIcon} size={16} /></span>
  ) : (
    <span className="runs__skip" aria-label="not checked"><Icon icon={SkipIcon} size={16} /></span>
  );
}

