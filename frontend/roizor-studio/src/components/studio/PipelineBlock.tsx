/*
 * The step panel's view of a real Python block (src/lib/pipeline.ts): which block in blocks/ it is and its step in
 * usecase/usecase.yaml, the steps it waits for and why, what it reads and writes, its settings as the next run uses
 * them, and how it went in the latest run. Settings are read here and changed on ShelfGuard's Rules page (or
 * usecase/rules.yaml), so the Studio and the desk can't disagree about them.
 */
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CodeBlock } from "@/components/ui/code-block";
import { Spinner } from "@/components/ui/spinner";
import { ArrowRightIcon } from "@/lib/icons";
import { usePipeline } from "@/lib/pipeline";
import { navigate } from "@/lib/router";
import { Icon } from "./Icon";
import { PanelSection } from "./PropertiesPanel";

const STATUS_TONE: Record<string, "success" | "danger" | "warning" | "neutral"> = { ok: "success", failed: "danger", denied: "warning" };

export function PipelineBlockSections({ block }: { block: string }) {
  const p = usePipeline(true);
  const step = p.data?.steps.find((s) => s.block === block);
  if (p.loading && !p.data)
    return (
      <PanelSection title="Python block">
        <span className="label-row small muted">
          <Spinner size={14} /> Reading usecase.yaml…
        </span>
      </PanelSection>
    );
  if (!step)
    return (
      <PanelSection title="Python block">
        <p className="small muted">
          {p.error
            ? `blocks/${block}: the desk API isn't answering, so its manifest and last run can't be read. Start it from the repo root: python -m uv run python demo/server.py --data-dir data/out`
            : `blocks/${block} is not a step of usecase/usecase.yaml.`}
        </p>
      </PanelSection>
    );
  const last = step.last;
  return (
    <>
      <PanelSection title="Python block" aside={<Badge tone="purple">{`v${step.version}`}</Badge>}>
        <p className="small">{step.description}</p>
        <dl className="report__facts">
          <dt className="muted small">Block</dt>
          <dd className="mono small">{step.files.code}</dd>
          <dt className="muted small">Step</dt>
          <dd className="small">
            <span className="mono">{step.id}</span> <span className="muted">in {p.data?.usecase}</span>
          </dd>
          <dt className="muted small">Tested by</dt>
          <dd className="mono small">{step.files.test}</dd>
          <dt className="muted small">Waits for</dt>
          <dd className="small">
            {step.after.length ? (
              step.after.map((a) => (
                <span key={a.step} className="pipe-dep">
                  <span className="mono">{a.step}</span> <span className="muted">({a.via})</span>
                </span>
              ))
            ) : (
              <span className="muted">Nothing: it reads the data folder</span>
            )}
          </dd>
          <dt className="muted small">Reads</dt>
          <dd className="small mono">{step.reads.join(", ") || "–"}</dd>
          <dt className="muted small">Writes</dt>
          <dd className="small mono">{step.writes.join(", ") || "–"}</dd>
          <dt className="muted small">Hands on</dt>
          <dd className="small mono">{step.outputs.join(", ") || "–"}</dd>
          {step.model_role && (
            <>
              <dt className="muted small">Model</dt>
              <dd className="small">
                <span className="mono">{step.model || "offline"}</span> <span className="muted">({`${step.model_role} role`})</span>
              </dd>
            </>
          )}
        </dl>
      </PanelSection>

      <PanelSection title="Settings" aside={<span className="small muted">read-only here</span>}>
        <CodeBlock code={JSON.stringify(step.settings, null, 2)} language="json" wrap maxHeight={260} />
        <p className="small muted">
          The manifest's defaults, then usecase.yaml, then usecase/rules.yaml: what the next run uses. Change them on ShelfGuard's Rules page.
        </p>
        <Button variant="secondary" size="sm" iconRight={<Icon icon={ArrowRightIcon} />} onClick={() => navigate("/shelfguard/rules")}>
          Open the rules
        </Button>
      </PanelSection>

      <PanelSection
        title="Latest run"
        aside={last ? <Badge tone={STATUS_TONE[last.status] ?? "neutral"} dot>{`${last.status} · ${last.seconds.toFixed(2)}s`}</Badge> : undefined}
      >
        {last ? (
          <>
            {last.error && <p className="small runs__err">{last.error}</p>}
            {last.writes.length > 0 && (
              <dl className="report__facts">
                {last.writes.map((w) => (
                  <div key={`${w.kind}-${w.target}`} className="pipe-fact">
                    <dt className="muted small mono">{w.target}</dt>
                    <dd className="small">{w.rows != null ? `${w.rows.toLocaleString("en-IN")} rows${w.kind.startsWith("planned") ? " (planned: dry run)" : ""}` : w.kind}</dd>
                  </div>
                ))}
              </dl>
            )}
            {last.notes.map((n) => (
              <p key={n} className="small muted">{n}</p>
            ))}
            <p className="small muted">{`${last.model_calls} model calls${last.cached_calls ? ` (${last.cached_calls} from the cache, $0)` : ""} · ${p.data?.last_run?.dry_run ? "dry run" : "live"} on ${p.data?.last_run?.data_dir ?? "the data folder"}`}</p>
          </>
        ) : (
          <p className="small muted">No run yet. Test run runs the real chain.</p>
        )}
      </PanelSection>
    </>
  );
}
