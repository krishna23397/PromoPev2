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
import { OverviewView } from "@/components/shelfguard/Overview";
import { DeductionsView } from "@/components/shelfguard/Deductions";
import { AgreementsView } from "@/components/shelfguard/Agreements";
import { QualityView, RulesView } from "@/components/shelfguard/DataRules";
import { VisitsView } from "@/components/shelfguard/Visits";
import { MetricsView, ResearchView, RunView } from "@/components/shelfguard/Prove";
import { ChatView } from "@/components/shelfguard/Chat";
import { ErrorBox } from "@/components/shelfguard/parts";
import { PlayIcon } from "@/lib/icons";
import { useRailOpen } from "@/lib/rail";
import { navigate } from "@/lib/router";
import { useMedia } from "@/lib/useMedia";
import { STEPS, finishedAt, num, parsePath, running, sectionPath, stepProgress, useApi, useJob, type Overview, type Quality, type RunConfig } from "@/lib/shelfguard";

/** The left panel's widths in px, as in the Studio: the rail (48 closed, 212 open) and the places beside it */
const RAIL_PX = { closed: 48, open: 212 };
const MENU_PX = 236;
const MENU_MIN_PX = 200;
const pct = (px: number) => Math.round((px / Math.max(720, window.innerWidth - 24)) * 1000) / 10;

export default function ShelfGuardPage({ path }: { path: string }) {
  const { section, id } = parsePath(path);
  const s = SECTIONS[section];
  const narrow = useMedia("(max-width: 1100px)");
  const [railOpen, toggleRail] = useRailOpen(false);
  const railW = railOpen ? RAIL_PX.open : RAIL_PX.closed;
  const sizes = useMemo(() => ({ menu: Math.min(50, pct(railW + MENU_PX)), menuMin: Math.min(45, pct(railW + MENU_MIN_PX)) }), [railW]);
  const ov = useApi<Overview & { results_at?: string }>("/api/overview");
  const retailers = useApi<Record<string, string>>("/api/retailers");
  const quality = useApi<Quality>("/api/quality");
  const { job, start } = useJob();
  const [runError, setRunError] = useState("");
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

  const run = async (over: Partial<RunConfig> = {}) => {
    setRunError("");
    const cfg = await fetch("/api/config", { cache: "no-store" }).then((r) => r.json() as Promise<{ defaults: RunConfig; current: RunConfig }>).catch(() => null);
    const base = cfg ? { ...cfg.defaults, ...(cfg.current?.source ? cfg.current : {}) } : {};
    try {
      await start({ ...base, ...over });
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
  const dataset = o ? (o.data_dir.split(/[\\/]/).pop() ?? o.data_dir) : "";
  const meta = o
    ? [
        `Data set "${dataset}"`,
        `${num(o.deductions)} deductions`,
        `${num(o.agreements)} agreement files`,
        `as of ${o.as_of_date}`,
        `${o.run?.model && o.run.model !== "offline" ? o.run.model : "offline"} (${o.config.method === "agent" ? "rules + agent" : "rules"}, ${o.config.match_method} matching${o.config.data_quality_gate ? ", gate on" : ""})`,
      ].join(" · ")
    : ov.error
      ? ""
      : "Reading the last run…";

  /** ROIzor's rail: the Optimization studio is the Studio's home; other places open their own route */
  const onRail = (r: RailId) => (railRoutes[r] ? navigate(railRoutes[r]) : r === "optimization" && navigate("/"));

  const chat = section === "ask" || section === "inspect";
  const body = (() => {
    switch (section) {
      case "overview":
        return <OverviewView overview={o} error={ov.error} retailers={retailers.data ?? {}} />;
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
    <header className="view__head">
      <div className="view__title">
        <h1 id="sg-title">{s.title}</h1>
        <p className="muted">{s.lead}</p>
        {meta && <p className="small muted">{meta}</p>}
      </div>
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
          {o?.score && !busy && <Badge className="sg-passbadge" tone={o.score.passed ? "success" : "danger"} dot>{o.score.passed ? "Passes the test" : "Fails the test"}</Badge>}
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
          <Button variant="primary" size="sm" icon={<Icon icon={PlayIcon} />} loading={busy} disabled={busy} onClick={() => run()}>
            {busy ? "Running" : "Run again"}
          </Button>
        </div>
      </header>
      <div className="studio__frame">
        <main className="studio__design" aria-labelledby="sg-title">
          <ResizablePanelGroup key={narrow ? "narrow" : "wide"} direction="horizontal" className="studio__body">
            <ResizablePanel key="menu" id={railOpen ? "sg-menu-rail-open" : "sg-menu"} defaultSize={sizes.menu} minSize={sizes.menuMin} maxSize={50}>
              <aside className="surface dock" aria-label="Navigation">
                <IconRail active="shelfguard" onChange={onRail} expanded={railOpen} onToggle={toggleRail} />
                <SectionPanel active={section} counts={counts} />
              </aside>
            </ResizablePanel>
            <ResizableHandle aria-label="Resize the menu" />
            <ResizablePanel key="view" id={railOpen ? "sg-view-rail" : "sg-view"} minSize={40}>
              <section className="surface studio__view sg-view" aria-label={s.title}>
                {chat ? (
                  <div className="sg-chatframe">
                    <div className="sg-chatframe__head">
                      <div className="view__inner">{head}</div>
                    </div>
                    {body}
                  </div>
                ) : (
                  <ScrollArea className="view" fade>
                    <div className="view__inner">
                      {head}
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
