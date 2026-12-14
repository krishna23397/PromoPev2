/*
 * Ask PromoPe (business questions) and Inspect PromoPe (how the solution is built): one conversation per mode, kept
 * for this visit. Each answer shows its text, a chart and table when it has rows, the tools it called (affectUI's
 * ToolCallCard, with their arguments), where its numbers come from, and what it cost. The assistant runs in Python
 * (shelfguard/assistant): a guard, a cache, memory in sqlite, a planner, a tool registry and a grounding check.
 */
import { useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { TextField } from "@/components/ui/text-field";
import { ThinkingLoader } from "@/components/ui/thinking-loader";
import { ToolCallCard } from "@/components/ui/tool-call-card";
import { Icon } from "@/components/studio/Icon";
import { MessageCircleQuestionIcon, PlusIcon, ScanSearchIcon, SendIcon, ShieldAlertIcon, SparklesIcon } from "@/lib/icons";
import { api, modelName, refreshAll, useApi, type ChatAnswer, type ModelLabels } from "@/lib/shelfguard";
import { BarChart, DataTable, Scatter } from "./parts";

const SUGGEST = {
  ask: [
    "Top stores where compliance is not met",
    "Retailers which have partial dispute amount",
    "Plot sales vs store visits",
    "Shops having more out of stock",
    "Retailers and their top stores with less compliance",
    "Which field executive has the best store visit",
    "What needs a person?",
    "Dispute summary",
  ],
  inspect: [
    "In what rules is this solution running?",
    "Which amendments don't have all the mandatory fields?",
    "How is data quality looking for this data?",
    "What is the model cost?",
    "Which is the best technique?",
    "How is weekly sales data used?",
    "Is all the data connected correctly?",
    "Where is it agentic, and why not plain Python?",
    "What are the security policies?",
    "set data_quality.gate true",
  ],
} as const;

type Mode = "ask" | "inspect";
type Turn = { q: string; a?: ChatAnswer; error?: string };

const SESSION_KEY = "roizor-promope-session";
const newSession = () => Math.random().toString(36).slice(2, 10);
const readSession = () => {
  try {
    const s = localStorage.getItem(SESSION_KEY) || newSession();
    localStorage.setItem(SESSION_KEY, s);
    return s;
  } catch {
    return newSession();
  }
};

const convos: Record<Mode, Turn[]> = { ask: [], inspect: [] };

export function ChatView({ mode }: { mode: Mode }) {
  const cfg = useApi<{ model_provider: string; models?: ModelLabels }>("/api/config");
  const provider = cfg.data?.model_provider ?? "";
  const chatModel = modelName(cfg.data?.models?.chat);
  const [session, setSession] = useState(readSession);
  const [turns, setTurns] = useState<Turn[]>(() => convos[mode]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  // On by default when .env has a model; the switch turns it off for this chat
  const [modelPick, setUseModel] = useState<boolean | null>(null);
  const useModel = modelPick ?? !!provider;
  const log = useRef<HTMLDivElement>(null);
  // A link can carry a question: /shelfguard/ask?q=… asks it once, when the page opens
  const asked = useRef(false);
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("q");
    if (q && !asked.current) {
      asked.current = true;
      ask(q);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    convos[mode] = turns;
    log.current?.scrollTo({ top: log.current.scrollHeight, behavior: "smooth" });
  }, [turns, mode]);

  const ask = async (question: string) => {
    const q = question.trim();
    if (!q || busy) return;
    setText("");
    setBusy(true);
    setTurns((t) => [...t, { q }]);
    try {
      const a = await api<ChatAnswer>("/api/chat", { method: "POST", body: { mode, question: q, session, use_model: useModel && !!provider } });
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, a } : x)));
      if (a.tools.some((x) => x.tool === "set_rule")) refreshAll();
    } catch (e) {
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, error: (e as Error).message } : x)));
    } finally {
      setBusy(false);
    }
  };
  const fresh = () => {
    const s = newSession();
    try {
      localStorage.setItem(SESSION_KEY, s);
    } catch {
      /* this visit only */
    }
    setSession(s);
    setTurns([]);
  };

  const isAsk = mode === "ask";
  return (
    <div className="sg-chat">
      <div className="sg-chat__log" ref={log}>
        <div className="sg-chat__inner" aria-live="polite">
          <div className="sg-chat__intro">
            <h2>
              <Icon icon={isAsk ? MessageCircleQuestionIcon : ScanSearchIcon} size={18} />
              {isAsk ? "Ask PromoPe: the business, from the data" : "Inspect PromoPe: how the solution works"}
            </h2>
            <p>
              {isAsk
                ? "Compliance by store and retailer, partial disputes, out of stock, sales against visits, the field team. Every number comes from a tool that read the files, and the answer shows which."
                : "The rules it runs on and how to change them, data quality, amendments missing terms, model cost, the best technique, data lineage, where it's agentic, and the security policies."}
            </p>
            <div className="sg-suggest">
              {SUGGEST[mode].map((s) => (
                <button key={s} type="button" onClick={() => ask(s)} disabled={busy}>
                  {s}
                </button>
              ))}
            </div>
          </div>

          {turns.map((t, i) => (
            <div key={i} style={{ display: "grid", gap: 10 }}>
              <p className="sg-q">{t.q}</p>
              {t.error ? (
                <div className="sg-a" data-refused>
                  <p className="sg-a__text">{t.error}</p>
                </div>
              ) : t.a ? (
                <Answer a={t.a} />
              ) : (
                <div className="sg-a">
                  <ThinkingLoader phases={["Checking the question", "Choosing the tools", "Reading the data", "Checking every number"]} />
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      <div className="sg-composer">
        <form
          className="sg-composer__inner"
          onSubmit={(e) => {
            e.preventDefault();
            ask(text);
          }}
        >
          <div className="sg-composer__row">
            <TextField
              aria-label={isAsk ? "Ask PromoPe" : "Inspect PromoPe"}
              placeholder={isAsk ? "Top stores where compliance is not met" : "How is data quality looking?"}
              value={text}
              onChange={(e) => setText(e.target.value)}
              maxLength={500}
              autoFocus
            />
            <Button type="submit" variant="primary" icon={<Icon icon={SendIcon} />} loading={busy} disabled={!text.trim()}>
              {isAsk ? "Ask" : "Inspect"}
            </Button>
          </div>
          <div className="sg-composer__foot">
            <span className="small muted">
              {provider ? "The model plans which tools to call; without it a keyword planner answers with no model calls." : "Offline: a keyword planner picks the tools, with no model calls. Set MODEL_PROVIDER in .env to let a model plan."}
            </span>
            <span style={{ display: "flex", gap: 12, alignItems: "center" }}>
              {provider && <Switch size="sm" label={chatModel ? `Use ${chatModel}` : "Use the model"} checked={useModel} onChange={(e) => setUseModel(e.target.checked)} />}
              <Button type="button" variant="ghost" size="sm" icon={<Icon icon={PlusIcon} />} onClick={fresh}>
                New chat
              </Button>
            </span>
          </div>
        </form>
      </div>
    </div>
  );
}

function Answer({ a }: { a: ChatAnswer }) {
  const m = a.metrics;
  return (
    <article className="sg-a" data-refused={a.refused || undefined}>
      <h3>
        <Icon icon={a.refused ? ShieldAlertIcon : SparklesIcon} size={16} />
        {a.title}
      </h3>
      <p className="sg-a__text">{a.text}</p>
      {a.chart && a.rows.length > 0 && (a.chart.type === "scatter" ? <Scatter rows={a.chart.points ?? a.rows} x={a.chart.x} y={a.chart.y} id={a.chart.id} /> : <BarChart rows={a.rows} x={a.chart.x} y={a.chart.y} label={a.chart.label} />)}
      {a.rows.length > 0 && <DataTable label={a.title} rows={a.rows} limit={25} />}
      {a.tools.length > 0 && (
        <div className="sg-a__tools">
          {a.tools.map((t, i) => (
            <ToolCallCard key={i} name={t.tool} status="success" summary={`${t.rows} rows${t.cached ? " · cached" : ""}`} duration={t.ms} args={t.args} />
          ))}
        </div>
      )}
      {a.citations.length > 0 && (
        <div className="sg-chips" aria-label="Sources">
          {a.citations.slice(0, 8).map((c, i) => (
            <Badge key={i} tone="neutral" title={c.quote}>{`${c.source} ${c.id}`}</Badge>
          ))}
        </div>
      )}
      <div className="sg-a__foot">
        <span>{`${m.planner} planner`}</span>
        <span>{`${Math.round(m.latency_ms)} ms`}</span>
        <span>{`${m.model_calls} model calls`}</span>
        <span>{`${m.input_tokens}/${m.output_tokens} tokens`}</span>
        <span>{`$${m.cost_usd.toFixed(4)}`}</span>
        {m.cache_hit && <span>answered before: from the cache, no tokens used</span>}
        {m.grounded === false && <span className="sev-error">ungrounded answer replaced by the tool's text</span>}
        {a.guard.length > 0 && <span>{`guard: ${a.guard.join("; ")}`}</span>}
        <span>{`rules ${a.versions?.rules ?? ""} · data ${a.versions?.data ?? ""}`}</span>
      </div>
    </article>
  );
}
