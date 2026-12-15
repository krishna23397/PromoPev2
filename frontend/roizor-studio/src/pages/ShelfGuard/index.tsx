/*
 * ShelfGuard: the Trade promotions (CPG) business area's workspace, at /shelfguard/<place>[/<id>].
 *
 * Laid out as the Studio is: its top bar (the ROIzor logo, the breadcrumb, the last run and Run again), then the
 * left panel – ROIzor's rail with ShelfGuard pressed and, beside it, ShelfGuard's places in the library panel
 * (Nav.tsx: drag to rearrange) – and the page in the Studio's view frame. Drag the line between them to resize.
 * Everything is read from the Python desk API (demo/server.py), so what you see is what the blocks produced; every
 * run is a dry run.
 */
import { useEffect, useMemo, useState } from "react";

import "@/styles/shelfguard.css";
import { Badge } from "@/components/ui/badge";
import { Breadcrumb } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { Spinner } from "@/components/ui/spinner";
import { Icon } from "@/components/studio/Icon";
import { IconRail, railRoutes, type RailId } from "@/components/studio/IconRail";
import { Logo } from "@/components/studio/Logo";
import { SectionPanel, SECTIONS, type Counts } from "@/components/shelfguard/Nav";
import { KpisView } from "@/components/shelfguard/Kpis";
import { ConfigureView } from "@/components/shelfguard/Configure";
import { OverviewView } from "@/components/shelfguard/Overview";
import { DeductionsView } from "@/components/shelfguard/Deductions";
import { AgreementsView } from "@/components/shelfguard/Agreements";
import { QualityView, RulesView } from "@/components/shelfguard/DataRules";
import { VisitsView } from "@/components/shelfguard/Visits";
import { MetricsView, ResearchView, RunView } from "@/components/shelfguard/Prove";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { ChatView } from "@/components/shelfguard/Chat";
import { AskPanel } from "@/components/shelfguard/AskPanel";
import { ErrorBox } from "@/components/shelfguard/parts";
import { ScopeBar } from "@/components/shelfguard/ScopeBar";
import { getScope, isEverything, scopeBody, useScope } from "@/lib/scope";
import { MessageCircleQuestionIcon, PlayIcon } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { useMedia } from "@/lib/useMedia";
import { STEPS, finishedAt, parsePath, pct as share, running, sectionPath, stepProgress, useApi, useJob, type Overview, type Quality, type RunConfig, type Score } from "@/lib/shelfguard";

/** The pass test's five numbers, for the badge's tooltip */
const passLine = (s: Score) =>
  [
    `Right deal ${share(s.match_accuracy)} (need 90%)`,
    `Right finding on planted lines ${share(s.finding_accuracy)} (need 85%)`,
    `Filed automatically ${share(s.auto_rate)} (need 60%)`,
    `Valid lines filed ${s.valid_filed} (need 0)`,
    `Filings without evidence ${s.evidence_gaps} (need 0)`,
  ].join("\n");

/** The left panel's widths in px, as in the Studio: the rail (48 closed, 212 open) and the places beside it */
const RAIL_PX = { closed: 48, open: 212 };
const MENU_PX = 236;
const MENU_MIN_PX = 200;
/** The ShelfGuard menu as a strip of icons, on the pages the rail leads to (Configure, KPIs) */
const MENU_COMPACT_PX = 60;
/** The pages the master filter applies to: every page that reads deductions, deals, visits or KPIs, the chat and runs */
const SCOPED = new Set(["overview", "analyst", "review-data", "deductions", "disputes", "agreements", "visits", "kpis", "run", "ask", "inspect"]);
const pct = (px: number) => Math.round((px / Math.max(720, window.innerWidth - 24)) * 1000) / 10;

export default function ShelfGuardPage({ path }: { path: string }) {
  const { section, id } = parsePath(path);
  // A place the menu doesn't know (an old link, or a reload mid-update) opens the Overview, never a blank page
  const s = SECTIONS[section] ?? SECTIONS.overview;
  const narrow = useMedia("(max-width: 1100px)");
  // The menu that leads to the page opens; the other shrinks. On ShelfGuard's own pages the rail closes to icons; on
  // the pages the rail leads to (Configure, KPIs) it opens with names and the ShelfGuard menu shrinks to icons. The
  // rail's toggle still works, until the next move between the two kinds of page
  const railPage = section === "kpis" || section === "configure" || section === "ask" || section === "inspect";
  // The ShelfGuard menu's tile opens or shrinks it, and the rail does the opposite; the rail's own toggle still works.
  // Both go back to the page's choice on the next move between the two kinds of page
  const [pick, setPick] = useState<{ railPage: boolean; menuCompact?: boolean; railOpen?: boolean } | null>(null);
  const picked = pick && pick.railPage === railPage ? pick : null;
  const menuCompact = picked?.menuCompact ?? railPage;
  const railOpen = picked?.railOpen ?? menuCompact;
  const toggleRail = () => setPick({ railPage, menuCompact, railOpen: !railOpen });
  const toggleMenu = () => setPick({ railPage, menuCompact: !menuCompact });
  const railW = railOpen ? RAIL_PX.open : RAIL_PX.closed;
  const menuW = menuCompact ? MENU_COMPACT_PX : MENU_PX;
  const sizes = useMemo(
    () => ({ menu: Math.min(50, pct(railW + menuW)), menuMin: Math.min(45, pct(railW + (menuCompact ? MENU_COMPACT_PX : MENU_MIN_PX))) }),
    [railW, menuW, menuCompact],
  );
  const ov = useApi<Overview & { results_at?: string }>("/api/overview");
  const retailers = useApi<Record<string, string>>("/api/retailers");
  const quality = useApi<Quality>("/api/quality");
  const { job, start } = useJob();
  const scope = useScope();
  const filtered = !isEverything(scope);
  const [runError, setRunError] = useState("");
  const [asking, setAsking] = useState(false);
  const busy = running(job);
  const o = ov.data;

  useEffect(() => {
    document.title = `${s.title} · ShelfGuard · ROIzor`;
    return () => {
      document.title = "ROIzor Studio";
    };
  }, [s.title]);
  // /shelfguard alone opens the Overview
  useEffect(() => {
    if (path === "/shelfguard") navigate(sectionPath("overview"), { replace: true });
  }, [path]);

  /** Starts a run with the settings in use, changed by `over`; a run that cannot start throws */
  const runOrThrow = async (over: Partial<RunConfig> = {}) => {
    setRunError("");
    const cfg = await fetch("/api/config", { cache: "no-store" }).then((r) => r.json() as Promise<{ defaults: RunConfig; current: RunConfig }>).catch(() => null);
    const base = cfg ? { ...cfg.defaults, ...(cfg.current?.source ? cfg.current : {}) } : {};
    // A run follows the master filter: the blocks, and the model, read only its slice
    await start({ ...base, scope: scopeBody(getScope()), ...over });
  };
  /** As Run again: a run that cannot start shows its error at the top of the page */
  const run = async (over: Partial<RunConfig> = {}) => {
    try {
      await runOrThrow(over);
    } catch (e) {
      setRunError((e as Error).message);
    }
  };

  const errors = (quality.data?.issues ?? []).filter((i) => i.severity === "error").length;
  const counts: Counts = o
    ? {
        analyst: { value: o.analyst },
        "review-data": { value: o.review_data, tone: "danger" },
        disputes: { value: o.filed },
        quality: { value: errors, tone: errors ? "danger" : undefined },
        deductions: { value: o.deductions },
      }
    : {};

  const progress = stepProgress(job?.log ?? []);
  const done = Object.keys(progress).length;


  /** ROIzor's rail: the Optimization studio is the Studio's home; other places open their own route */
  const onRail = (r: RailId) => (railRoutes[r] ? navigate(railRoutes[r]) : r === "optimization" && navigate("/"));

  const chat = section === "ask" || section === "inspect";
  const body = (() => {
    switch (section) {
      case "overview":
        return <OverviewView overview={o} error={ov.error} retailers={retailers.data ?? {}} />;
      case "kpis":
        return <KpisView />;
      case "configure":
        // New data from an upload or a connector is run whole: the filter's retailers may not be in it
        return <ConfigureView job={job} onRun={(c) => runOrThrow({ scope: null, ...c })} />;
      case "analyst":
      case "review-data":
      case "deductions":
      case "disputes":
        return <DeductionsView key={`${section}${window.location.search}`} section={section} id={id} overview={o} retailers={retailers.data ?? {}} />;
      case "agreements":
        return <AgreementsView id={id} />;
      case "visits":
        return <VisitsView id={id} />;
      case "quality":
        return <QualityView busy={busy} onRun={(gate) => run({ data_quality_gate: gate }).then(() => navigate(sectionPath("run")))} />;
      case "rules":
        return <RulesView />;
      case "run":
        return <RunView job={job} onRun={(c) => start(c).then(() => undefined)} />;
      case "research":
        return <ResearchView overview={o} />;
      case "metrics":
        return <MetricsView />;
      case "ask":
      case "inspect":
        return <ChatView key={section} mode={section} />;
    }
  })();

  const head = (
    <header className={chat ? "view__head sg-playhead" : "view__head"}>
      <div className="view__title">
        {/* The Playground's tabs say where you are; its title stays for screen readers */}
        <h1 id="sg-title" className={chat ? "sr-only" : undefined}>{s.title}</h1>
      </div>
      {chat && (
        // The Playground's two assistants, as tabs: each has its own address, so a link can open either
        <SegmentedControl<"ask" | "inspect">
          kind="tabs"
          className="sg-playtabs"
          aria-label="Assistant"
          value={section}
          onChange={(m) => navigate(sectionPath(m))}
          options={[
            { value: "ask", label: "Ask ShelfGuard" },
            { value: "inspect", label: "Inspect ShelfGuard" },
          ]}
        />
      )}
    </header>
  );

  return (
    <div className="studio">
      <header className="app-header">
        <div className="app-header__start">
          <a href="/" className="app-header__brand" aria-label="ROIzor Studio home" onClick={(e) => (e.preventDefault(), navigate("/"))}>
            <Logo height={26} />
            <Badge tone="warning" className="app-header__studio">STUDIO</Badge>
          </a>
          <Separator orientation="vertical" className="app-header__sep" />
          <Breadcrumb
            className="app-header__crumbs"
            separator="slash"
            items={[
              { label: "Trade promotions (CPG)", href: "/shelfguard", onClick: (e) => (e.preventDefault(), navigate(sectionPath("overview"))) },
              { label: "ShelfGuard", href: "/shelfguard", onClick: (e) => (e.preventDefault(), navigate(sectionPath("overview"))) },
              { label: s.title },
            ]}
          />
          {o?.score && !busy && <Badge className="sg-passbadge" tone={o.score.passed ? "success" : "danger"} dot title={passLine(o.score)}>{o.score.passed ? "Passes the test" : "Fails the test"}</Badge>}
        </div>
        {/* The Studio's top bar has its modes in the middle; ShelfGuard's places are in the panel, so it's empty */}
        <span aria-hidden />
        <div className="app-header__end" aria-live="polite">
          {busy ? (
            <span className="label-row small">
              <Spinner size={14} />
              <strong>{`Running ${Math.min(done + 1, 9)} of 9`}</strong>
              <span className="muted">{STEPS[Math.min(done, 8)].name}</span>
            </span>
          ) : job?.already ? (
            <span className="small muted sg-lastrun" title="Same data, settings, rules, code and models as the run on screen. Run & prove › Run anyway repeats it, with repeated model answers from the cache at $0.">
              {`Already finished at ${finishedAt(job.already.finished_at)}: not run again, no tokens used`}
            </span>
          ) : (
            o?.results_at && <span className="small muted sg-lastrun">{`Last run ${o.results_at}`}</span>
          )}
          <Separator orientation="vertical" className="app-header__sep" />
          {!chat && (
            <Button variant="secondary" size="sm" icon={<Icon icon={MessageCircleQuestionIcon} />} aria-haspopup="dialog" aria-expanded={asking} onClick={() => setAsking(true)}>
              Ask ShelfGuard
            </Button>
          )}
          <Button variant="primary" size="sm" icon={<Icon icon={PlayIcon} />} loading={busy} disabled={busy} onClick={() => run()} title={filtered ? "Runs the 9 blocks on the filter's retailers and months only; every other line keeps its last result" : undefined}>
            {busy ? "Running" : filtered ? "Run the filter" : "Run again"}
          </Button>
        </div>
      </header>
      <AskPanel open={asking && !chat} onClose={() => setAsking(false)} />
      <div className="studio__frame">
        <main className="studio__design" aria-labelledby="sg-title">
          <ResizablePanelGroup key={narrow ? "narrow" : "wide"} direction="horizontal" className="studio__body">
            <ResizablePanel key="menu" id={`sg-menu${railOpen ? "-rail-open" : ""}${menuCompact ? "-compact" : ""}`} defaultSize={sizes.menu} minSize={sizes.menuMin} maxSize={50}>
              <aside className="surface dock" aria-label="Navigation">
                <IconRail active={section === "kpis" || section === "configure" ? section : chat ? "playground" : "shelfguard"} onChange={onRail} expanded={railOpen} onToggle={toggleRail} />
                <SectionPanel active={section} counts={counts} compact={menuCompact} onToggle={toggleMenu} />
              </aside>
            </ResizablePanel>
            <ResizableHandle aria-label="Resize the menu" />
            <ResizablePanel key="view" id={`sg-view${railOpen ? "-rail" : ""}${menuCompact ? "-compact" : ""}`} minSize={40}>
              <section className="surface studio__view sg-view" aria-label={s.title}>
                {chat ? (
                  <div className="sg-chatframe">
                    <div className="sg-chatframe__head">
                      <div className="view__inner">
                        {head}
                        <ScopeBar />
                      </div>
                    </div>
                    {body}
                  </div>
                ) : (
                  // No edge fades: a mask on the page's scroller repaints the whole page on every scroll frame,
                  // which flickered with the sticky headers and the lists inside
                  <ScrollArea className="view">
                    <div className="view__inner">
                      {head}
                      {SCOPED.has(section) && <ScopeBar count={o ? { shown: o.deductions, total: o.all_deductions ?? o.deductions } : undefined} />}
                      {runError && <ErrorBox error={runError} />}
                      {ov.error && section !== "overview" && !o && <ErrorBox error={ov.error} />}
                      {body}
                    </div>
                  </ScrollArea>
                )}
              </section>
            </ResizablePanel>
          </ResizablePanelGroup>
        </main>
      </div>
    </div>
  );
}
