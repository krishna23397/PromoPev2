/*
 * ShelfGuard's places, in the Studio's library panel beside the ROIzor rail: the panel header (the business area on a
 * tile), then the places in four groups – the library's eyebrow headings and one-line rows – each with a count Badge
 * where one helps (lines that need a person, lines held for data, disputes filed, data errors).
 *
 * You arrange it: drag a place within its group, or press Alt+↑ / Alt+↓ on it. The order is kept in this browser;
 * Reset puts it back.
 */
import { useState, type DragEvent, type KeyboardEvent } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Icon } from "@/components/studio/Icon";
import {
  ChartColumnIcon,
  DashboardIcon,
  DatabaseZapIcon,
  HandCoinsIcon,
  InboxIcon,
  MessageCircleQuestionIcon,
  MicroscopeIcon,
  PlayIcon,
  ReceiptIcon,
  RotateCcwIcon,
  ScanSearchIcon,
  ScrollTextIcon,
  ShieldAlertIcon,
  SlidersHorizontalIcon,
  StoreIcon,
  type IconData,
} from "@/lib/icons";
import { navigate } from "@/lib/router";
import { NAV_GROUPS, sectionPath, useMenuOrder, type NavGroupId, type SectionId } from "@/lib/shelfguard";

export const SECTIONS: Record<SectionId, { label: string; icon: IconData; group: NavGroupId; title: string; lead: string }> = {
  overview: { label: "Overview", icon: DashboardIcon, group: "recover", title: "Overview", lead: "What the last run recovered, what waits for a person, and whether it passed the test." },
  analyst: { label: "Analyst queue", icon: InboxIcon, group: "recover", title: "Analyst queue", lead: "Lines a person must decide: over the auto-file limit, no such deal, or too few visits. Each has a brief." },
  "review-data": { label: "Review data", icon: ShieldAlertIcon, group: "recover", title: "Review data", lead: "Lines the data-quality gate held back because they rest on data with an error. Fix the data, then run again." },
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

export function SectionPanel({ active, counts }: { active: SectionId; counts: Counts }) {
  const { order, move, step, reset, custom } = useMenuOrder();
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
      <div className="phead">
        <span className="phead__tile" data-brand aria-hidden>
          <Icon icon={ReceiptIcon} size={18} />
        </span>
        <span className="phead__text">
          <span className="panel__title">ShelfGuard</span>
          <p className="phead__sub small muted">Trade promotions (CPG)</p>
        </span>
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
