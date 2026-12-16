/*
 * Ask ShelfGuard: business questions, one conversation at a time, kept in this browser with a History of past chats.
 * The start screen shows ready-made FAQs, already answered from the data (no model, free). Each chat may ask a set
 * number of questions (the rules' chat.session_question_limit); the composer counts them down, warns at the last one,
 * and a full chat shows its cost receipt. Every answer says who answered it: a FAQ, the rules (sure, so no model), the
 * cache, the agent, or the rules because the AI budget was spent, and it says so when it is not sure. Each answer shows its text, a chart and table when it has rows, the tools it called (affectUI's
 * ToolCallCard, with their arguments), where its numbers come from, and what it cost. The assistant runs in Python
 * (shelfguard/assistant): a guard, a cache, memory in sqlite, a planner, a tool registry and a grounding check.
 */
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { Popover } from "@/components/ui/popover";
import { Switch } from "@/components/ui/switch";
import { TextField } from "@/components/ui/text-field";
import { ThinkingLoader } from "@/components/ui/thinking-loader";
import { ToolCallCard } from "@/components/ui/tool-call-card";
import { Icon } from "@/components/studio/Icon";
import { AlertIcon, FileTextIcon, FilterIcon, HandCoinsIcon, HistoryIcon, LightbulbIcon, MessageCircleQuestionIcon, PackageIcon, PlusIcon, ReceiptIcon, ScanSearchIcon, SendIcon, ShieldAlertIcon, SparklesIcon, StoreIcon, TrashIcon, UsersIcon, type IconData } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { api, higher, humanize, lower, modelName, refreshAll, useApi, type ChatAnswer, type Faqs, type Level, type ModelLabels, type SessionUsage } from "@/lib/shelfguard";
import { getScope, scopeBody } from "@/lib/scope";
import { BarChart, DataTable, Scatter } from "./parts";

type Mode = "ask";

/**
 * The starter questions, grouped by what a CPG trade-marketing team looks after. The wording of each question is
 * what the offline planner matches on, so keep it as it is when you move one.
 */
const SUGGEST: Record<Mode, { title: string; icon: IconData; questions: string[] }[]> = {
  ask: [
    { title: "Promotion compliance", icon: StoreIcon, questions: ["Top stores where compliance is not met", "Retailers and their top stores with less compliance"] },
    { title: "Deductions & disputes", icon: HandCoinsIcon, questions: ["Retailers which have partial dispute amount", "Dispute summary", "What needs a person?"] },
    { title: "On-shelf & sell-through", icon: PackageIcon, questions: ["Shops having more out of stock", "Plot sales vs store visits"] },
    { title: "Field execution", icon: UsersIcon, questions: ["Which field executive has the best store visit", "Which stores have the fewest store visits?"] },
  ],
};

/**
 * What to ask next after an answer: the other questions on the same topic, then one from the next topic, leaving out
 * any already asked. A question typed in your own words is matched by the answer's title; failing that, the first
 * questions not yet asked.
 */
function followUps(mode: Mode, asked: string[], title?: string, max = 3): string[] {
  const seen = new Set(asked.map((q) => q.trim().toLowerCase()));
  const fresh = (q: string) => !seen.has(q.toLowerCase());
  const groups = SUGGEST[mode];
  const last = asked[asked.length - 1]?.trim().toLowerCase();
  const at = groups.findIndex((g) => g.questions.some((q) => q.toLowerCase() === last || q.toLowerCase() === title?.toLowerCase()));
  const order = at < 0 ? groups : [groups[at], ...groups.slice(at + 1), ...groups.slice(0, at)];
  const same = at < 0 ? [] : groups[at].questions.filter(fresh);
  const others = order.slice(at < 0 ? 0 : 1).map((g) => g.questions.filter(fresh));
  // The same topic first, then the first fresh question of each topic after it
  const picks = [...same.slice(0, max - 1), ...others.map((qs) => qs[0]).filter(Boolean)];
  return [...new Set(picks)].slice(0, max);
}

/** The welcome, in the words a CPG trade-marketing team uses */
const WELCOME: Record<Mode, { title: string; text: string }> = {
  ask: {
    title: "What would you like to know about your promotions?",
    text: "Ask about promotion compliance in store, retailer deductions and disputes, out-of-stocks and sell-through, across your retailers, stores and field reps. Every answer is worked out from your data and shows where each number comes from.",
  },
};

type Turn = { q: string; a?: ChatAnswer; error?: string };

/*
 * The chats, kept in this browser so a conversation is still there after you leave the page or reload it. Each chat's
 * id is also its session on the server, whose memory keeps the context of follow-up questions.
 */
type Chat = { id: string; mode: Mode; title: string; at: number; turns: Turn[] };
const CHATS_KEY = "roizor-promope-chats";
const CURRENT_KEY = (mode: Mode) => `roizor-promope-chat-${mode}`;
const MAX_CHATS = 30;
const newId = () => Math.random().toString(36).slice(2, 10);

function loadChats(): Chat[] {
  try {
    const v = JSON.parse(localStorage.getItem(CHATS_KEY) || "[]");
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
}

function storeChats(chats: Chat[]) {
  // The newest first; when the browser runs out of room, the oldest chats go first
  let keep = [...chats].sort((a, b) => b.at - a.at).slice(0, MAX_CHATS);
  while (keep.length) {
    try {
      localStorage.setItem(CHATS_KEY, JSON.stringify(keep));
      return;
    } catch {
      keep = keep.slice(0, -1);
    }
  }
}

/** Saves one chat's finished turns (a question still being answered is not saved) */
function saveChat(id: string, mode: Mode, turns: Turn[]) {
  const done = turns.filter((t) => t.a || t.error);
  const others = loadChats().filter((c) => c.id !== id);
  storeChats(done.length ? [{ id, mode, title: done[0].q, at: Date.now(), turns: done }, ...others] : others);
}

function currentChat(mode: Mode): { id: string; turns: Turn[] } {
  try {
    const id = localStorage.getItem(CURRENT_KEY(mode));
    const chat = id ? loadChats().find((c) => c.id === id && c.mode === mode) : undefined;
    if (chat) return { id: chat.id, turns: chat.turns };
  } catch {
    /* a new chat */
  }
  return { id: newId(), turns: [] };
}

function rememberCurrent(mode: Mode, id: string) {
  try {
    localStorage.setItem(CURRENT_KEY(mode), id);
  } catch {
    /* this visit only */
  }
}

/** When a chat was last used, the way people say it: just now, 5 min ago, yesterday, 12 Dec */
function lastUsed(at: number): string {
  const min = Math.round((Date.now() - at) / 60000);
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  const h = Math.round(min / 60);
  if (h < 24) return `${h} h ago`;
  if (h < 48) return "yesterday";
  return new Date(at).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

const chatLine = (c: Chat) => `${c.turns.length} question${c.turns.length === 1 ? "" : "s"} · ${lastUsed(c.at)}`;

export function ChatView({ mode }: { mode: Mode }) {
  const cfg = useApi<{ model_provider: string; models?: ModelLabels }>("/api/config");
  const provider = cfg.data?.model_provider ?? "";
  const chatModel = modelName(cfg.data?.models?.chat);
  const [start] = useState(() => currentChat(mode));
  const [session, setSession] = useState(start.id);
  const [turns, setTurns] = useState<Turn[]>(start.turns);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState<Chat[]>(() => loadChats().filter((c) => c.mode === mode));
  const [historyOpen, setHistoryOpen] = useState(false);
  // The chat on screen, for an answer that arrives after you switched chats
  const current = useRef(session);
  current.current = session;
  useEffect(() => rememberCurrent(mode, session), [mode, session]);
  // On by default when .env has a model; the switch turns it off for this chat
  const [modelPick, setUseModel] = useState<boolean | null>(null);
  const useModel = modelPick ?? !!provider;
  const log = useRef<HTMLDivElement>(null);
  // The ready-made answers (on the master filter), and what this chat has used
  const faq = useApi<Faqs>(mode === "ask" ? "/api/faq" : null);
  const [usage, setUsage] = useState<SessionUsage | null>(null);
  useEffect(() => {
    let live = true;
    setUsage(null);
    api<SessionUsage>(`/api/chat/session?session=${encodeURIComponent(session)}`)
      .then((u) => live && setUsage(u))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [session]);
  const full = !!usage && usage.limit > 0 && usage.left === 0;
  const faqQuestions = new Set((faq.data?.faqs ?? []).map((f) => f.question.toLowerCase()));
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
    log.current?.scrollTo({ top: log.current.scrollHeight, behavior: "smooth" });
  }, [turns]);
  const reloadHistory = () => setHistory(loadChats().filter((c) => c.mode === mode));

  const ask = async (question: string) => {
    const q = question.trim();
    // A full chat still opens a ready-made FAQ: those are free and not counted
    if (!q || busy || (full && !faqQuestions.has(q.toLowerCase()))) return;
    const id = session;
    const base = turns;
    setText("");
    setBusy(true);
    setTurns([...base, { q }]);
    let turn: Turn;
    try {
      const a = await api<ChatAnswer>("/api/chat", { method: "POST", body: { mode, question: q, session: id, use_model: useModel && !!provider, scope: scopeBody(getScope()) } });
      turn = { q, a };
      if (a.session && current.current === id) setUsage(a.session);
      if (a.tools.some((x) => x.tool === "set_rule")) refreshAll();
    } catch (e) {
      turn = { q, error: (e as Error).message };
    }
    // Saved even if you left the page while it was being answered
    const done = [...base, turn];
    saveChat(id, mode, done);
    if (current.current === id) setTurns(done);
    reloadHistory();
    setBusy(false);
  };
  const fresh = () => {
    setSession(newId());
    setTurns([]);
  };
  const openChat = (c: Chat) => {
    setSession(c.id);
    setTurns(c.turns);
    setHistoryOpen(false);
  };
  const forget = (id: string) => {
    storeChats(loadChats().filter((c) => c.id !== id));
    if (id === session) fresh();
    reloadHistory();
  };

  const isAsk = mode === "ask";
  return (
    <div className="sg-chat">
      <div className="sg-chat__log" ref={log}>
        <div className="sg-chat__inner" aria-live="polite">
          {/* The welcome and the starter questions, until the conversation starts (New chat brings them back) */}
          {turns.length === 0 && (
            <div className="sg-welcome">
              <span className="sg-welcome__tile" aria-hidden>
                <Icon icon={isAsk ? MessageCircleQuestionIcon : ScanSearchIcon} size={22} />
              </span>
              <h2>{WELCOME[mode].title}</h2>
              <p>{WELCOME[mode].text}</p>
              {(faq.data?.faqs.length ?? 0) > 0 && (
                <section className="sg-faq" aria-label="Frequently asked, answered already">
                  <h3>
                    <Icon icon={LightbulbIcon} size={15} />
                    Answered already, from your data
                    <Badge tone="success" size="sm">free · no AI</Badge>
                  </h3>
                  <div className="sg-faq__list">
                    {faq.data!.faqs.map((f) => (
                      <article key={f.id} className="sg-faq__card">
                        <span className="sg-faq__topic small">{f.topic}</span>
                        <h4>{f.question}</h4>
                        <p className="small">{f.text}</p>
                        {f.rows > 0 && (
                          <button type="button" className="sg-link small" onClick={() => ask(f.question)} disabled={busy}>
                            {`See the ${f.rows} rows`}
                          </button>
                        )}
                      </article>
                    ))}
                  </div>
                </section>
              )}
              <h3 className="sg-starters__title">Or ask your own</h3>
              <div className="sg-starters">
                {SUGGEST[mode].map((g) => (
                  <section key={g.title} className="sg-starter" aria-label={g.title}>
                    <h3>
                      <Icon icon={g.icon} size={15} />
                      {g.title}
                    </h3>
                    {g.questions.map((q) => (
                      <button key={q} type="button" onClick={() => ask(q)} disabled={busy}>
                        {q}
                      </button>
                    ))}
                  </section>
                ))}
              </div>
              {/* Your last chats, to carry on where you left off */}
              {history.length > 0 && (
                <section className="sg-recent" aria-label="Recent chats">
                  <h3>
                    <Icon icon={HistoryIcon} size={15} />
                    Pick up where you left off
                  </h3>
                  <div className="sg-recent__list">
                    {history.slice(0, 3).map((c) => (
                      <button key={c.id} type="button" onClick={() => openChat(c)}>
                        <span className="sg-recent__title">{c.title}</span>
                        <span className="small muted">{chatLine(c)}</span>
                      </button>
                    ))}
                  </div>
                </section>
              )}
            </div>
          )}

          {/* Once the chat has started, the ready-made questions stay at its top: still free, still not counted */}
          {turns.length > 0 && (faq.data?.faqs.length ?? 0) > 0 && (
            <details className="sg-faqbar" open>
              <summary>
                <Icon icon={LightbulbIcon} size={14} />
                Ready-made answers
                <Badge tone="success" size="sm">free · not counted</Badge>
              </summary>
              <div className="sg-faqbar__list">
                {faq.data!.faqs.map((f) => (
                  <button key={f.id} type="button" className="sg-next__q" title={f.text} onClick={() => ask(f.question)} disabled={busy}>
                    {f.question}
                  </button>
                ))}
              </div>
            </details>
          )}

          {turns.map((t, i) => (
            <div key={i} style={{ display: "grid", gap: 10 }}>
              <p className="sg-q">{t.q}</p>
              {t.error ? (
                <div className="sg-a" data-refused>
                  <p className="sg-a__text">{t.error}</p>
                </div>
              ) : t.a ? (
                <>
                  <Answer a={t.a} agent={chatModel} onAsk={i === turns.length - 1 && !full ? ask : undefined} />
                  {/* Under the latest answer only: what to ask next */}
                  {i === turns.length - 1 && !busy && !full && (() => {
                    const next = followUps(mode, turns.map((x) => x.q), t.a.title);
                    return next.length ? (
                      <div className="sg-next" role="group" aria-label="Ask next">
                        <span className="sg-next__label small muted">
                          <Icon icon={SparklesIcon} size={14} />
                          Ask next
                        </span>
                        {next.map((q) => (
                          <button key={q} type="button" className="sg-next__q" onClick={() => ask(q)}>
                            {q}
                          </button>
                        ))}
                      </div>
                    ) : null;
                  })()}
                </>
              ) : (
                <div className="sg-a">
                  <ThinkingLoader phases={["Checking the question", "Choosing the tools", "Reading the data", "Checking every number"]} />
                </div>
              )}
            </div>
          ))}
          {full && usage && !busy && <Receipt usage={usage} onNew={() => fresh()} />}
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
              aria-label={isAsk ? "Ask ShelfGuard" : "Inspect ShelfGuard"}
              placeholder={isAsk ? "Ask about compliance, deductions, out-of-stocks or sell-through…" : "Ask about the rules, the data, AI cost or security…"}
              value={text}
              onChange={(e) => setText(e.target.value)}
              maxLength={500}
              autoFocus
              disabled={full}
            />
            <Button type="submit" variant="primary" icon={<Icon icon={SendIcon} />} loading={busy} disabled={!text.trim() || full}>
              {isAsk ? "Ask" : "Inspect"}
            </Button>
          </div>
          <div className="sg-composer__foot">
            {/* Who answers: the agent (a model plans the tools) or the offline rules */}
            <span className="sg-agent" data-on={(useModel && !!provider) || undefined} role="status">
              <Icon icon={SparklesIcon} size={14} />
              {useModel && provider ? `Agent on · ${chatModel || provider}` : provider ? "Agent off · offline rules" : "Offline rules · no model set up"}
            </span>
            {usage && <QuestionCounter usage={usage} />}
            <span style={{ display: "flex", gap: 12, alignItems: "center" }}>
              {provider && <Switch size="sm" label="Use the agent" checked={useModel} onChange={(e) => setUseModel(e.target.checked)} />}
              {history.length > 0 && (
                <span className="anchor">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    icon={<Icon icon={HistoryIcon} />}
                    aria-haspopup="dialog"
                    aria-expanded={historyOpen}
                    onClick={() => {
                      reloadHistory();
                      setHistoryOpen((o) => !o);
                    }}
                  >
                    History
                  </Button>
                  <Popover open={historyOpen} onClose={() => setHistoryOpen(false)} side="top" align="end" width={380} title="Your chats">
                    <ul className="sg-history">
                      {history.map((c) => (
                        <li key={c.id} data-current={c.id === session || undefined}>
                          <button type="button" className="sg-history__open" onClick={() => openChat(c)} aria-current={c.id === session || undefined}>
                            <span className="sg-recent__title">{c.title}</span>
                            <span className="small muted">{c.id === session ? `Open now · ${chatLine(c)}` : chatLine(c)}</span>
                          </button>
                          <IconButton variant="ghost" size="sm" icon={TrashIcon} label="Delete this chat" onClick={() => forget(c.id)} />
                        </li>
                      ))}
                    </ul>
                  </Popover>
                </span>
              )}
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

/**
 * The level of each bar in an answer's chart, by what it measures, on the same scale as the Overview and KPIs pages.
 * A measure with no good or bad (units sold, tool calls) keeps the brand colour.
 */
function chartLevel(y: string, rows: Record<string, unknown>[]): ((v: number, row: Record<string, unknown>) => Level | undefined) | undefined {
  const num = (v: unknown) => (typeof v === "number" ? v : Number(v) || 0);
  switch (y) {
    // A store's failed deal-months against the months checked: half or more needs action, any is worth watching
    case "months_failed":
      return (v, r) => {
        const share = v / Math.max(1, num(r.months_checked));
        return share >= 0.5 ? "act" : v > 0 ? "watch" : "ok";
      };
    // A retailer's share of all the money over the fee: as the Overview's bars, 10% or less on track, 20% or less watch
    case "partial_inr": {
      const total = rows.reduce((t, r) => t + num(r[y]), 0);
      return (v) => lower(total ? v / total : 0, 0.1, 0.2);
    }
    // Out of stock on a share of the store's visits: 5% or less on track, 10% or less watch
    case "out_of_stock_visits":
      return (_, r) => lower(num(r.oos_rate_pct), 5, 10);
    case "compliance_pct":
      return (v) => higher(v, 95, 85);
    // A field executive's visit quality, out of 100
    case "score":
      return (v) => higher(v, 80, 60);
    // Where the lines went: earned or filed is on track, a person must look at the analyst queue, bad data needs action
    case "lines":
      return (_, r) => ({ none: "ok", auto_filed: "ok", analyst: "watch", review_data: "act" } as Record<string, Level>)[String(r.route)];
    case "count":
      return (v) => (v === 0 ? "ok" : "watch");
    case "match":
      return (v) => higher(v, 0.9, 0.9);
    // A store's deal-months with no visit can't be checked: none on track, a quarter or less watch
    case "visits":
      return (_, r) => (num(r.deal_months) ? lower(num(r.months_unvisited) / num(r.deal_months), 0, 0.25) : undefined);
    default:
      return undefined;
  }
}

/** Each chart's measure in plain words, whatever label the tool gave it */
const CHART_LABEL: Record<string, string> = {
  months_failed: "Months each store missed the deal",
  partial_inr: "Deducted above the agreed fee (₹)",
  units: "Units sold",
  out_of_stock_visits: "Visits that found the product out of stock",
  compliance_pct: "Stores that kept the deal (%)",
  score: "Visit quality score, out of 100",
  lines: "Deduction lines",
  count: "Data issues found",
  match: "Deals matched correctly",
  calls: "Times each tool was used",
  visits: "Store visits",
};

/** A document's name for people: "docs/SECURITY.md" is the security policy, a block's manifest is its step */
function docName(source: string): string {
  const known: Record<string, string> = {
    SECURITY: "Security policy",
    PROMOPE_REVIEW: "Solution review",
    CHECKLIST: "Review checklist",
    README: "Read me",
    SCHEMA: "Data schema",
  };
  const block = source.match(/^blocks\/([^/]+)\//);
  if (block) return `Step: ${humanize(block[1])}`;
  const agreement = source.match(/agreements\/(A\d+)/i);
  if (agreement) return `Agreement ${agreement[1].toUpperCase()}`;
  const stem = source.split("/").pop()?.replace(/\.[a-z]+$/i, "") ?? source;
  return known[stem.toUpperCase()] ?? humanize(stem.toLowerCase());
}

/** Inline markdown: **bold**, *italic* and `code` */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|__[^_]+__|`[^`]+`|\*[^*\s][^*]*\*)/).map((t, i) => {
    if (/^(\*\*|__)[\s\S]+(\*\*|__)$/.test(t) && t.length > 4) return <strong key={i}>{t.slice(2, -2)}</strong>;
    if (/^`[\s\S]+`$/.test(t)) return <code key={i}>{t.slice(1, -1)}</code>;
    if (/^\*[^*][\s\S]*\*$/.test(t)) return <em key={i}>{t.slice(1, -1)}</em>;
    return t;
  });
}

/** Markdown as people read it: headings, numbered and bullet lists, paragraphs, bold, italic and code */
function Markdown({ text, className }: { text: string; className?: string }) {
  const out: ReactNode[] = [];
  let para: string[] = [];
  let list: { ordered: boolean; start: number; items: string[] } | null = null;
  const flushPara = () => {
    if (para.length) out.push(<p key={`p${out.length}`}>{inline(para.join(" "))}</p>);
    para = [];
  };
  const flushList = () => {
    if (list) {
      const items = list.items.map((b, i) => <li key={i}>{inline(b)}</li>);
      out.push(list.ordered ? <ol key={`l${out.length}`} start={list.start}>{items}</ol> : <ul key={`l${out.length}`}>{items}</ul>);
    }
    list = null;
  };
  for (const raw of text.trim().split("\n")) {
    const line = raw.trim().replace(/^>\s?/, "");
    if (!line || /^([-*_])\1{2,}$/.test(line)) {
      flushPara();
      flushList();
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    const numbered = line.match(/^(\d+)[.)]\s+(.*)$/);
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    if (heading) {
      flushPara();
      flushList();
      out.push(<h5 key={`h${out.length}`}>{inline(heading[1].replace(/^\*\*(.*)\*\*$/, "$1"))}</h5>);
    } else if (numbered || bullet) {
      flushPara();
      const ordered = !!numbered;
      if (!list || list.ordered !== ordered) {
        flushList();
        list = { ordered, start: numbered ? Number(numbered[1]) : 1, items: [] };
      }
      list.items.push(numbered ? numbered[2] : bullet![1]);
    } else if (list && /^\s{2,}/.test(raw)) {
      // An indented line goes on with the list item above it
      list.items[list.items.length - 1] += ` ${line}`;
    } else {
      flushList();
      para.push(line);
    }
  }
  flushPara();
  flushList();
  return <div className={`sg-md${className ? ` ${className}` : ""}`}>{out}</div>;
}

/** A passage of a document. One cut mid-sentence says so with … */
function Passage({ text }: { text: string }) {
  const t = text.trim();
  return <Markdown className="sg-passage" text={/^[a-z]/.test(t) ? `…${t}` : t} />;
}

/** A search answer: each passage found, under its document's name and section */
function SearchAnswer({ a }: { a: ChatAnswer }) {
  // The tool's text is "[source] passage | [source] passage | …", in the order of its rows
  const parts = a.text
    .split(/\s\|\s(?=\[)/)
    .map((p) => p.match(/^\[([^\]]+)\]\s*([\s\S]*)$/))
    .filter((m): m is RegExpMatchArray => m !== null);
  if (!parts.length) return <Markdown text={a.text} />;
  return (
    <div className="sg-found">
      {parts.map((m, i) => {
        const row = a.rows[i] as { source?: string; title?: string } | undefined;
        const source = m[1];
        // The tool sends the first 240 characters of each passage
        const cut = m[2].trim().length >= 238;
        return (
          <section key={i} className="sg-found__item">
            <header>
              <Icon icon={FileTextIcon} size={14} />
              <strong>{docName(source)}</strong>
              {row?.title && row.source === source && <span className="muted">{` · ${row.title}`}</span>}
            </header>
            <Passage text={cut ? `${m[2].trim()}…` : m[2]} />
          </section>
        );
      })}
    </div>
  );
}

/** Who answered, in words, and what it cost: the free routes say $0 so the saving is visible */
const ROUTES: Record<string, { label: string; tone: "success" | "warning" | "neutral"; title: string }> = {
  faq: { label: "Ready-made answer · $0", tone: "success", title: "A frequently asked question, answered from the data by its tool: no model" },
  rules_first: { label: "Answered without AI · $0", tone: "success", title: "The rules were sure what you asked, so the model was not called" },
  cache: { label: "Answered before · $0", tone: "success", title: "The same question on the same data was answered before: no tokens used" },
  budget: { label: "AI budget reached · rules answered", tone: "warning", title: "Today's or this month's AI budget is spent, so the rules answered at no cost" },
};

/** What a full chat used: shown when it reaches its question limit */
function Receipt({ usage, onNew }: { usage: SessionUsage; onNew: () => void }) {
  return (
    <section className="sg-receipt" aria-label="This chat's receipt">
      <h3>
        <Icon icon={ReceiptIcon} size={16} />
        {`This chat has used its ${usage.limit} questions`}
      </h3>
      <dl className="report__facts">
        <dt>Questions asked</dt>
        <dd>{usage.asked}</dd>
        <dt>Answered at no cost</dt>
        <dd>{`${usage.free_answers} of ${usage.answers}${usage.cache_hits ? ` (${usage.cache_hits} from earlier answers)` : ""}`}</dd>
        <dt>AI model calls</dt>
        <dd>{usage.model_calls}</dd>
        <dt>Tokens</dt>
        <dd>{`${usage.input_tokens.toLocaleString("en-IN")} in · ${usage.output_tokens.toLocaleString("en-IN")} out`}</dd>
        <dt>Cost of this chat</dt>
        <dd><b>{`$${usage.cost_usd.toFixed(4)}`}</b></dd>
      </dl>
      <p className="small muted" style={{ margin: 0 }}>The ready-made answers on the start screen stay free. Start a new chat to keep asking.</p>
      <Button variant="primary" size="sm" icon={<Icon icon={PlusIcon} />} onClick={onNew} style={{ justifySelf: "start" }}>
        Start a new chat
      </Button>
    </section>
  );
}

/** "12 of 20 questions left · $0.0031 so far", with a reminder at the last question */
function QuestionCounter({ usage }: { usage: SessionUsage }) {
  const cost = `$${usage.cost_usd.toFixed(4)} so far`;
  if (!usage.limit) return <span className="sg-counter small">{cost}</span>;
  const left = usage.left ?? 0;
  const last = left === 1;
  return (
    <span className="sg-counter small" data-last={last || undefined} data-full={left === 0 || undefined} role="status" aria-live="polite">
      {left === 0 ? "No questions left in this chat" : last ? "Last question in this chat" : `${left} of ${usage.limit} questions left`}
      {` · ${cost}`}
    </span>
  );
}

/** Said plainly when the assistant is not sure, with where to look instead */
function Unsure({ u, onAsk }: { u: NonNullable<ChatAnswer["unsure"]>; onAsk?: (q: string) => void }) {
  return (
    <div className="sg-unsure" role="note">
      <p>
        <Icon icon={AlertIcon} size={15} />
        <span><b>Not sure. </b>{u.message}</span>
      </p>
      <div className="sg-unsure__links">
        {u.look.map((l) => (
          <Button key={l.path} variant="secondary" size="sm" onClick={() => navigate(l.path)}>{l.label}</Button>
        ))}
        {onAsk && u.reason !== "numbers" && u.try.map((q) => (
          <button key={q} type="button" className="sg-next__q" onClick={() => onAsk(q)}>{q}</button>
        ))}
      </div>
    </div>
  );
}

function Answer({ a, agent, onAsk }: { a: ChatAnswer; agent?: string; onAsk?: (q: string) => void }) {
  const m = a.metrics;
  const search = a.tools.some((t) => t.tool === "search");
  const byModel = m.planner === "model";
  const route = a.route ? ROUTES[a.route] : undefined;
  return (
    <article className="sg-a" data-refused={a.refused || undefined}>
      <h3>
        <Icon icon={a.refused ? ShieldAlertIcon : SparklesIcon} size={16} />
        {search ? "What the documents say" : a.title}
        {route ? (
          <Badge className="sg-a__by" tone={route.tone} dot title={route.title}>{route.label}</Badge>
        ) : (
          <Badge className="sg-a__by" tone={byModel ? "purple" : "neutral"} dot>
            {byModel ? `Agent · ${agent || "model"}` : "Offline rules"}
          </Badge>
        )}
        {a.versions?.scope && a.versions.scope !== "all" && (
          <Badge tone="purple" icon={<Icon icon={FilterIcon} size={12} />} title="The master filter this answer was worked out on: the tools and the model saw only this slice">
            {a.versions.scope}
          </Badge>
        )}
      </h3>
      {a.unsure && <Unsure u={a.unsure} onAsk={onAsk} />}
      {search ? <SearchAnswer a={a} /> : <Markdown text={a.text} />}
      {a.chart && a.rows.length > 0 && (a.chart.type === "scatter" ? <Scatter rows={a.chart.points ?? a.rows} x={a.chart.x} y={a.chart.y} id={a.chart.id} /> : <BarChart rows={a.rows} x={a.chart.x} y={a.chart.y} label={CHART_LABEL[a.chart.y] ?? a.chart.label} level={chartLevel(a.chart.y, a.rows)} />)}
      {/* A search's rows are the passages above, so they aren't repeated as a table */}
      {!search && a.rows.length > 0 && <DataTable label={a.title} rows={a.rows} limit={25} />}
      {/* How it was answered (the tools, the sources, the time and cost): there for anyone who asks, folded away */}
      <details className="sg-a__how">
        <summary>How this answer was worked out</summary>
        {a.steps && a.steps.length > 0 && (
          <ol className="small" style={{ margin: "4px 0", paddingLeft: 20, display: "grid", gap: 2 }} aria-label="Steps">
            {a.steps.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
        )}
        {a.context && (
          <div className="sg-chips" aria-label="Context window">
            <Badge tone="neutral" title="Recent questions and answers this answer could see">{`Context: ${a.context.turns} of ${a.context.window_turns} turns`}</Badge>
            {a.context.summary && <Badge tone="neutral" title={a.context.summary}>Older turns summarised</Badge>}
            {Object.entries(a.context.remembered).map(([k, v]) => (
              <Badge key={k} tone="purple" title="Remembered from this chat: a follow-up can say it instead of the id">{`remembers ${k.replace(/_id$/, "")} ${v}`}</Badge>
            ))}
            <Badge tone="neutral" title="The conversation text given to the model, about 4 characters a token">{`~${a.context.tokens} context tokens`}</Badge>
          </div>
        )}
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
      </details>
    </article>
  );
}
