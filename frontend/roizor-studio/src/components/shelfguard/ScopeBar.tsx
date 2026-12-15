/*
 * The master filter's bar, over every page it applies to: which retailers, and which months.
 *
 * Built for a large ledger: the retailer list is searched, not scrolled (at most 200 rows are drawn; type to narrow),
 * biggest exposure first, with each retailer's lines and money; choices are drafted and applied together, so picking
 * twenty retailers is one read, not twenty. Time frames count back from the latest month the data holds.
 */
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Popover } from "@/components/ui/popover";
import { TextField } from "@/components/ui/text-field";
import { Icon } from "@/components/studio/Icon";
import { CalendarIcon, ChevronDownIcon, FilterIcon, SearchIcon, StoreIcon, XIcon } from "@/lib/icons";
import { inrShort, num, useApi, type ScopeChoices, type ScopeRetailer } from "@/lib/shelfguard";
import {
  clearScope,
  isEverything,
  monthName,
  presetOf,
  presetSpan,
  retailerText,
  setScope,
  spanText,
  useScope,
  type Preset,
} from "@/lib/scope";

const SHOWN = 200;

/** `count`: the lines the filter holds and the ledger holds, when the page knows them */
export function ScopeBar({ count }: { count?: { shown: number; total: number } }) {
  const scope = useScope();
  const choices = useApi<ScopeChoices>("/api/scope");
  const names = useMemo(() => Object.fromEntries((choices.data?.retailers ?? []).map((r) => [r.id, r.name])), [choices.data]);
  const on = !isEverything(scope);
  return (
    <div className="sg-scope" role="group" aria-label="Filter: retailers and time frame" data-active={on || undefined}>
      <span className="sg-scope__label">
        <Icon icon={FilterIcon} size={14} />
        Filter
      </span>
      <RetailerPicker retailers={choices.data?.retailers ?? []} chosen={scope.retailers} names={names} />
      <PeriodPicker months={choices.data?.months ?? []} last={choices.data?.last ?? ""} />
      {on && (
        <Button variant="ghost" size="sm" icon={<Icon icon={XIcon} />} onClick={clearScope}>
          Clear
        </Button>
      )}
      {count && on && (
        <span className="small muted sg-scope__count" aria-live="polite">{`${num(count.shown)} of ${num(count.total)} lines`}</span>
      )}
    </div>
  );
}

function RetailerPicker({ retailers, chosen, names }: { retailers: ScopeRetailer[]; chosen: string[]; names: Record<string, string> }) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<Set<string>>(new Set());
  const [q, setQ] = useState("");
  const begin = () => {
    setDraft(new Set(chosen));
    setQ("");
    setOpen(true);
  };
  // Biggest exposure first; the search matches the name or the id
  const sorted = useMemo(() => [...retailers].sort((a, b) => b.amount - a.amount || a.id.localeCompare(b.id)), [retailers]);
  const needle = q.trim().toLowerCase();
  const matches = needle ? sorted.filter((r) => r.id.toLowerCase().includes(needle) || r.name.toLowerCase().includes(needle)) : sorted;
  const shown = matches.slice(0, SHOWN);
  const toggle = (id: string) =>
    setDraft((d) => {
      const n = new Set(d);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  const apply = () => {
    // Every retailer ticked is the same as none: no retailer filter
    setScope({ retailers: draft.size === retailers.length ? [] : [...draft] });
    setOpen(false);
  };
  return (
    <span className="sg-scope__pick">
      <Button variant={chosen.length ? "secondary" : "ghost"} size="sm" icon={<Icon icon={StoreIcon} />} aria-haspopup="dialog" aria-expanded={open} onClick={() => (open ? setOpen(false) : begin())}>
        {retailerText({ retailers: chosen, from: "", to: "" }, names)}
        <Icon icon={ChevronDownIcon} size={14} />
      </Button>
      <Popover open={open} onClose={() => setOpen(false)} title="Retailers" description={`${num(retailers.length)} in the data, biggest deductions first`} width={400}>
        <div className="sg-scope__panel">
          <TextField size="sm" placeholder="Search a name or id" value={q} onChange={(e) => setQ(e.target.value)} prefix={<Icon icon={SearchIcon} size={14} />} clearable onClear={() => setQ("")} aria-label="Search retailers" />
          <div className="sg-scope__tools small">
            <button type="button" className="sg-link" onClick={() => setDraft((d) => new Set([...d, ...matches.map((r) => r.id)]))}>
              {needle ? `Tick the ${num(matches.length)} found` : "Tick all"}
            </button>
            <button type="button" className="sg-link" onClick={() => setDraft(new Set())}>Untick all</button>
            <span className="muted">{draft.size ? `${num(draft.size)} ticked` : "None ticked: all retailers"}</span>
          </div>
          <ul className="sg-scope__list" aria-label="Retailers">
            {shown.map((r) => (
              <li key={r.id}>
                <label className="sg-scope__row">
                  <input type="checkbox" checked={draft.has(r.id)} onChange={() => toggle(r.id)} />
                  <span className="sg-scope__name">
                    {r.name || r.id} <span className="muted mono small">{r.id}</span>
                  </span>
                  <span className="small muted sg-scope__fig">{`${num(r.lines)} lines · ${inrShort(r.amount)}`}</span>
                </label>
              </li>
            ))}
            {!shown.length && <li className="small muted" style={{ padding: 8 }}>No retailer matches.</li>}
          </ul>
          {matches.length > SHOWN && <p className="small muted" style={{ margin: 0 }}>{`Showing ${SHOWN} of ${num(matches.length)}: search to narrow.`}</p>}
          <div className="sg-scope__foot">
            <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="primary" size="sm" onClick={apply}>Apply</Button>
          </div>
        </div>
      </Popover>
    </span>
  );
}

function PeriodPicker({ months, last }: { months: string[]; last: string }) {
  const scope = useScope();
  const years = useMemo(() => [...new Set(months.map((m) => m.slice(0, 4)))].sort().reverse(), [months]);
  const [open, setOpen] = useState(false);
  const [preset, setPreset] = useState<Preset>("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const begin = () => {
    const p = presetOf(scope, last, years);
    setPreset(p);
    setFrom(scope.from || months[0] || "");
    setTo(scope.to || last);
    setOpen(true);
  };
  const options: { value: Preset; label: string }[] = [
    { value: "all", label: "All time" },
    { value: "last1", label: "Latest month" },
    { value: "last3", label: "Last 3 months" },
    { value: "last6", label: "Last 6 months" },
    { value: "last12", label: "Last 12 months" },
    { value: "ytd", label: "Year to date" },
    ...years.map((y) => ({ value: `year:${y}` as Preset, label: `Year ${y}` })),
    { value: "custom", label: "Custom months" },
  ];
  const span = preset === "custom" ? { from, to } : presetSpan(preset, last);
  const bad = preset === "custom" && !!from && !!to && from > to;
  const apply = () => {
    if (bad) return;
    setScope(span);
    setOpen(false);
  };
  const on = !!(scope.from || scope.to);
  return (
    <span className="sg-scope__pick">
      <Button variant={on ? "secondary" : "ghost"} size="sm" icon={<Icon icon={CalendarIcon} />} aria-haspopup="dialog" aria-expanded={open} onClick={() => (open ? setOpen(false) : begin())}>
        {spanText(scope)}
        <Icon icon={ChevronDownIcon} size={14} />
      </Button>
      <Popover open={open} onClose={() => setOpen(false)} title="Time frame" description={last ? `By the deduction's month; the latest month with data is ${monthName(last)}` : "By the deduction's month"} width={340}>
        <div className="sg-scope__panel">
          <div className="sg-scope__presets" role="radiogroup" aria-label="Time frame">
            {options.map((o) => (
              <label key={o.value} className="sg-scope__row">
                <input type="radio" name="sg-scope-period" checked={preset === o.value} onChange={() => setPreset(o.value)} />
                <span className="sg-scope__name">{o.label}</span>
                {o.value !== "custom" && o.value !== "all" && last && <span className="small muted sg-scope__fig">{spanText({ retailers: [], ...presetSpan(o.value, last) })}</span>}
              </label>
            ))}
          </div>
          {preset === "custom" && (
            <div className="sg-scope__months">
              <TextField size="sm" type="month" label="From" value={from} min={months[0]} max={last || undefined} onChange={(e) => setFrom(e.target.value)} />
              <TextField size="sm" type="month" label="To" value={to} min={months[0]} max={last || undefined} onChange={(e) => setTo(e.target.value)} error={bad ? "Must be after From" : undefined} />
            </div>
          )}
          <div className="sg-scope__foot">
            <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="primary" size="sm" disabled={bad} onClick={apply}>Apply</Button>
          </div>
        </div>
      </Popover>
    </span>
  );
}

/** A small "Filtered" badge, for places that show the filter is on without the bar */
export function ScopeBadge() {
  const scope = useScope();
  if (isEverything(scope)) return null;
  return <Badge tone="purple" icon={<Icon icon={FilterIcon} size={12} />}>Filtered</Badge>;
}
