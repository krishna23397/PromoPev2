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
  DatabaseIcon,
  DatabaseZapIcon,
  GripIcon,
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
  ShieldAlertIcon,
  SlidersHorizontalIcon,
  StoreIcon,
  type IconData,
} from "@/lib/icons";
import { navigate } from "@/lib/router";
import { NAV_GROUPS, sectionPath, useMenuOrder, type NavGroupId, type SectionId } from "@/lib/shelfguard";

/** Every place. `group`: its group in the ShelfGuard menu; none for the Playground's two tabs, which the rail opens */
export const SECTIONS: Record<SectionId, { label: string; icon: IconData; group: NavGroupId | null; title: string }> = {
  overview: { label: "Overview", icon: DashboardIcon, group: "recover", title: "Overview" },
  configure: { label: "Configure", icon: DatabaseIcon, group: "data", title: "Configure" },
  kpis: { label: "KPIs", icon: GaugeIcon, group: "recover", title: "KPIs" },
  analyst: { label: "Analyst queue", icon: InboxIcon, group: "recover", title: "Analyst queue" },
  "review-data": { label: "Review data", icon: ShieldAlertIcon, group: "recover", title: "Review data" },
  deductions: { label: "All deductions", icon: ReceiptIcon, group: "recover", title: "All deductions" },
  disputes: { label: "Disputes", icon: HandCoinsIcon, group: "recover", title: "Disputes" },
  agreements: { label: "Agreements", icon: ScrollTextIcon, group: "recover", title: "Agreements" },
  visits: { label: "Store visits", icon: StoreIcon, group: "data", title: "Store visits" },
  quality: { label: "Data quality", icon: DatabaseZapIcon, group: "data", title: "Data quality" },
  rules: { label: "Rules", icon: SlidersHorizontalIcon, group: "data", title: "Rules" },
  run: { label: "Run pipeline", icon: PlayIcon, group: "prove", title: "Run pipeline" },
  research: { label: "Research & proof", icon: MicroscopeIcon, group: "prove", title: "Research & proof" },
  metrics: { label: "AI metrics", icon: ChartColumnIcon, group: "prove", title: "AI metrics" },
  ask: { label: "Ask ShelfGuard", icon: MessageCircleQuestionIcon, group: null, title: "Playground" },
  inspect: { label: "Inspect ShelfGuard", icon: ScanSearchIcon, group: null, title: "Playground" },
};

export type Counts = Partial<Record<SectionId, { value: number; tone?: "danger" }>>;

/** The ShelfGuard menu. Compact: a strip of icons, each named on hover, on the pages the rail leads to */
export function SectionPanel({ active, counts, compact, onToggle }: { active: SectionId; counts: Counts; compact?: boolean; onToggle?: () => void }) {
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
    <nav className="panel sg-menu" aria-label="ShelfGuard" data-compact={compact || undefined}>
      <div className="phead">
        {onToggle ? (
          <button type="button" className="phead__tile sg-menu__toggle" data-brand aria-expanded={!compact} aria-label={compact ? "Open the ShelfGuard menu" : "Shrink the ShelfGuard menu to icons"} title={compact ? "Open the menu" : "Shrink the menu"} onClick={onToggle}>
            <Icon icon={ReceiptIcon} size={18} />
          </button>
        ) : (
          <span className="phead__tile" data-brand aria-hidden>
            <Icon icon={ReceiptIcon} size={18} />
          </span>
        )}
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
                      draggable={!compact}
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
                        aria-label={compact ? (count && count.value > 0 ? `${s.label}, ${count.value}` : s.label) : undefined}
                        title={compact ? s.label : undefined}
                        aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"
                        onClick={() => navigate(sectionPath(id))}
                        onKeyDown={(e) => onKey(e, g.id, id)}
                      >
                        <span className="sg-menu__grip" aria-hidden>
                          <Icon icon={GripIcon} size={12} />
                        </span>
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
      {custom && !compact && (
        <div className="panel__foot">
          <Button variant="ghost" size="sm" className="sg-menu__reset" icon={<Icon icon={RotateCcwIcon} />} onClick={reset}>
            Reset the order
          </Button>
        </div>
      )}
    </nav>
  );
}
