/*
 * ShelfGuard's one menu, in the Studio's library panel: the header (the business area on a tile, which opens a
 * switcher to the rest of ROIzor), then the places in four groups – the library's eyebrow headings and one-line rows –
 * each with a count Badge where one helps (lines that need a person, lines held for data, disputes filed, data
 * errors), and at the foot the account, the alerts and the theme.
 *
 * You arrange it: drag a place within its group, or press Alt+↑ / Alt+↓ on it. The order is kept in this browser;
 * Reset puts it back.
 */
import { useState, type DragEvent, type KeyboardEvent } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Popover } from "@/components/ui/popover";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Icon } from "@/components/studio/Icon";
import { AccountMenu, Notifications, ThemeToggle, railItems, railRoutes } from "@/components/studio/IconRail";
import {
  ChartColumnIcon,
  ChevronDownIcon,
  DashboardIcon,
  DatabaseIcon,
  DatabaseZapIcon,
  GaugeIcon,
  HandCoinsIcon,
  InboxIcon,
  MessageCircleQuestionIcon,
  MicroscopeIcon,
  PlayIcon,
  ReceiptIcon,
  RotateCcwIcon,
  ScanSearchIcon,
  ScrollTextIcon,
  SlidersHorizontalIcon,
  StoreIcon,
  type IconData,
} from "@/lib/icons";
import { navigate } from "@/lib/router";
import { NAV_GROUPS, sectionPath, useMenuOrder, type NavGroupId, type SectionId } from "@/lib/shelfguard";

export const SECTIONS: Record<SectionId, { label: string; icon: IconData; group: NavGroupId; title: string; lead: string }> = {
  overview: { label: "Overview", icon: DashboardIcon, group: "recover", title: "Overview", lead: "What the last run recovered, what waits for a person, and whether it passed the test." },
  configure: { label: "Configure", icon: DatabaseIcon, group: "data", title: "Configure", lead: "Where ShelfGuard reads its data: upload files, or set up a connector with its properties. Every upload is checked against the schema before it runs." },
  kpis: { label: "KPIs", icon: GaugeIcon, group: "recover", title: "KPIs", lead: "What the deals earned, what the shops delivered and what the retailers took back: money, store compliance, sales lift and out of stock, per retailer and per deal." },
  analyst: { label: "Analyst queue", icon: InboxIcon, group: "recover", title: "Analyst queue", lead: "Lines a person must decide: over the auto-file limit, no such deal, or too few visits. Each has a brief." },
  deductions: { label: "All deductions", icon: ReceiptIcon, group: "recover", title: "All deductions", lead: "Every deduction, its finding and where it went. Search by id, deal, retailer, shop or the note's text." },
  disputes: { label: "Disputes", icon: HandCoinsIcon, group: "recover", title: "Disputes", lead: "Unearned deductions filed automatically, each with its evidence pack. Every run is a dry run: nothing leaves until approved." },
  agreements: { label: "Agreements", icon: ScrollTextIcon, group: "recover", title: "Agreements", lead: "The signed promotion agreements and their amendments, as the retailer sent them. Open one to see its terms after every amendment, and the deductions that cite it." },
  visits: { label: "Store visits", icon: StoreIcon, group: "data", title: "Store visits", lead: "What the reps reported at each shop, checked against the till: notes against boxes, out of stock against units sold, and price cuts against the list price. A second look for people; it never changes a finding." },
  quality: { label: "Data quality", icon: DatabaseZapIcon, group: "data", title: "Data quality", lead: "Every issue in the files, per file and line, with what it would do in the real world. Run with the gate to hold lines that rest on bad data." },
  rules: { label: "Rules", icon: SlidersHorizontalIcon, group: "data", title: "Rules", lead: "The rules ShelfGuard runs on, from usecase/rules.yaml. Change one here or from Inspect PromoPe; the next run uses it." },
  run: { label: "Run pipeline", icon: PlayIcon, group: "prove", title: "Run pipeline", lead: "Set up a run: fresh data or a folder, the matching method, the gate, rules or agent. Every run is a dry run." },
  research: { label: "Research & proof", icon: MicroscopeIcon, group: "prove", title: "Research & proof", lead: "Which matching technique is best, measured: accuracy, latency, CPU and cost per method, and every line each one gets wrong." },
  metrics: { label: "AI metrics", icon: ChartColumnIcon, group: "prove", title: "AI metrics", lead: "How the assistant performs: latency, cache hits, model calls, tokens and cost, refused and ungrounded answers." },
  ask: { label: "Ask PromoPe", icon: MessageCircleQuestionIcon, group: "assistant", title: "Ask PromoPe", lead: "Business questions, answered from the data with the tools it called and where every number comes from." },
  inspect: { label: "Inspect PromoPe", icon: ScanSearchIcon, group: "assistant", title: "Inspect PromoPe", lead: "How the solution is built: its rules, data quality, model cost, the best technique, and why it's agentic where it is." },
};

export type Counts = Partial<Record<SectionId, { value: number; tone?: "danger" }>>;

/** ROIzor's other places, for the switcher on the menu's header (ShelfGuard, its KPIs and Configure are in the menu) */
const elsewhere = railItems.filter((r) => !["shelfguard", "kpis", "configure"].includes(r.id));

export function SectionPanel({ active, counts }: { active: SectionId; counts: Counts }) {
  const { order, move, step, reset, custom } = useMenuOrder();
  const [switching, setSwitching] = useState(false);
  const [drag, setDrag] = useState<{ id: SectionId; group: NavGroupId } | null>(null);
  const [over, setOver] = useState<{ id: SectionId; after: boolean } | null>(null);

  const onDragOver = (e: DragEvent<HTMLLIElement>, id: SectionId, group: NavGroupId) => {
    if (!drag || drag.group !== group) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    const box = e.currentTarget.getBoundingClientRect();
    const after = e.clientY > box.top + box.height / 2;
    if (over?.id !== id || over.after !== after) setOver({ id, after });
  };
  const onDrop = (e: DragEvent<HTMLLIElement>, group: NavGroupId) => {
    e.preventDefault();
    if (drag && over && drag.group === group && drag.id !== over.id) move(group, drag.id, over.id, over.after);
    setDrag(null);
    setOver(null);
  };
  const onKey = (e: KeyboardEvent<HTMLButtonElement>, group: NavGroupId, id: SectionId) => {
    if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    e.preventDefault();
    step(group, id, e.key === "ArrowUp" ? -1 : 1);
    // Focus follows the place it moved
    requestAnimationFrame(() => document.querySelector<HTMLElement>(`[data-nav="${id}"]`)?.focus());
  };

  return (
    <nav className="panel sg-menu" aria-label="ShelfGuard">
      <div className="phead anchor">
        <button type="button" className="sg-switch" aria-haspopup="dialog" aria-expanded={switching} onClick={() => setSwitching((o) => !o)} title="Go to another part of ROIzor">
          <span className="phead__tile" data-brand aria-hidden>
            <Icon icon={ReceiptIcon} size={18} />
          </span>
          <span className="phead__text">
            <span className="panel__title">ShelfGuard</span>
            <p className="phead__sub small muted">Trade promotions (CPG)</p>
          </span>
          <Icon icon={ChevronDownIcon} size={16} className="sg-switch__chev" />
        </button>
        <Popover open={switching} onClose={() => setSwitching(false)} side="bottom" align="start" width={260} title="ROIzor" description="The rest of ROIzor. ShelfGuard's own places are in this menu.">
          <ul className="sg-switch__list">
            {elsewhere.map((r) => {
              const opens = r.id === "optimization" || !!railRoutes[r.id];
              return (
                <li key={r.id}>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="palette-item sg-menu__item"
                    icon={<Icon icon={r.icon} />}
                    disabled={!opens}
                    title={opens ? undefined : "Not in this prototype"}
                    onClick={() => {
                      setSwitching(false);
                      navigate(railRoutes[r.id] ?? "/");
                    }}
                  >
                    <span className="sg-menu__label">{r.label}</span>
                    {r.group && <span className="small muted">{r.group}</span>}
                  </Button>
                </li>
              );
            })}
          </ul>
        </Popover>
      </div>
      <ScrollArea className="panel__body" fade>
        <div className="palette">
          {NAV_GROUPS.map((g) => (
            <section key={g.id} className="palette-group" aria-labelledby={`sg-nav-${g.id}`}>
              <h3 className="eyebrow palette-group__title" id={`sg-nav-${g.id}`}>{g.title}</h3>
              <ul className="sg-menu__list">
                {order[g.id].map((id) => {
                  const s = SECTIONS[id];
                  const count = counts[id];
                  return (
                    <li
                      key={id}
                      draggable
                      data-dragging={drag?.id === id || undefined}
                      data-over={over?.id === id && drag?.id !== id ? (over.after ? "after" : "before") : undefined}
                      onDragStart={(e) => {
                        setDrag({ id, group: g.id });
                        e.dataTransfer.effectAllowed = "move";
                        e.dataTransfer.setData("text/plain", id);
                      }}
                      onDragOver={(e) => onDragOver(e, id, g.id)}
                      onDragLeave={() => over?.id === id && setOver(null)}
                      onDrop={(e) => onDrop(e, g.id)}
                      onDragEnd={() => {
                        setDrag(null);
                        setOver(null);
                      }}
                    >
                      <Button
                        variant="ghost"
                        size="sm"
                        className="palette-item sg-menu__item"
                        data-nav={id}
                        icon={<Icon icon={s.icon} />}
                        aria-current={active === id ? "page" : undefined}
                        aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"
                        onClick={() => navigate(sectionPath(id))}
                        onKeyDown={(e) => onKey(e, g.id, id)}
                      >
                        <span className="sg-menu__label">{s.label}</span>
                        {count && count.value > 0 && <Badge className="sg-menu__count" count={count.value} max={999} tone={count.tone ?? "neutral"} />}
                      </Button>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </div>
      </ScrollArea>
      <div className="panel__foot">
        <div className="sg-menu__me">
          <AccountMenu side="top" />
          <span className="sg-menu__me-tools">
            <Notifications side="top" />
            <ThemeToggle side="top" />
          </span>
        </div>
        <p className="small muted">Drag a place to rearrange, or press Alt+↑/↓ on it.</p>
        {custom && (
          <Button variant="ghost" size="sm" className="sg-menu__reset" icon={<Icon icon={RotateCcwIcon} />} onClick={reset}>
            Reset the order
          </Button>
        )}
      </div>
    </nav>
  );
}
