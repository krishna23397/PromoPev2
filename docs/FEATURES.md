# ShelfGuard: features and highlights

ShelfGuard checks the promotion deductions retailers take from a consumer-goods company. For each deduction it decides whether the promotion was really earned. It reads the signed agreement and its amendments, the field reps' store visits and the weekly till sales. It files a dispute, with the evidence attached, for every deduction that was not earned. Anything it can't decide safely goes to a person, with a brief.

How to run it: `docs/RUN_AND_DEPLOY.md`. The figures below come from the standard data (`--seed 42`: 600 deductions, 122 agreements, 8,091 visits, about 60,000 weekly sales rows), run offline. The same code has been run on a ledger of 753,000 sales rows.

## Highlights

| | |
| --- | --- |
| **Passes the test, at no AI cost** | Correct agreement matched 100%, findings right 100%, 87.5% of unearned lines filed with no person involved, and **zero** earned deductions disputed. There are no model calls on the production path. |
| **Money recovered** | 105 unearned deductions worth ₹86,05,000 filed automatically, each with an evidence pack; 40 more go to an analyst with a brief instead of a blank screen. |
| **Fast** | All 600 lines are decided in about half a second. A full run, including reading every sales row, takes about 40 seconds. |
| **AI where it earns its keep** | Rules decide every finding, so the results are exact, explainable and free. AI is used only where a person would otherwise read across five files: the analyst investigation, uncertain matches, missing agreement terms, and open questions in the chat. |
| **Cost governance** | A spending cap per run, a daily and monthly AI budget for the chat, a question limit per chat, free ready-made answers, "rules first" answering, and a cache that never pays twice for the same answer. |
| **Safe by design** | Dry run by default, a ₹2,00,000 cap on automatic filing, a prompt-injection guard (14 of 24 attacks succeed without it, 0 with it), read-only SQL, grounding checks on every AI answer, and secret redaction. |
| **Rules are settings, not code** | Every threshold, phrase list and limit is in `usecase/rules.yaml`. Each is validated, can be changed from the app, and is versioned on every answer. |
| **Production-ready** | One process, no database server. The systemd and nginx files to deploy on any cloud VM are included, along with 343 tests and strict typing. |

---

## 1. The web app (frontend)

React 19 and TypeScript, built with Vite and the affectUI design system, at `frontend/roizor-studio`. It is the ROIzor Studio shell with ShelfGuard as its "Trade promotions (CPG)" business area. Everything on screen is read from the Python API, so what you see is what the pipeline produced.

### Across every page

- **Master filter (top right).** Choose retailers and a time frame, and every page, count, chart and chat answer narrows to that slice. The retailer list is searched rather than scrolled, with the biggest exposure first, so it copes with 1,000 or more retailers. Choices apply together, so picking twenty retailers is one request.
- **Side panel.** A row opens its detail on the right, over a full-width list. The list stays live: pressing another row swaps the panel in place, the arrows step to the previous or next line, and Escape closes it.
- **Top bar.** A breadcrumb, the last run's time, a **Passes the test** badge, and **Run again**.
- **Navigation.** Places are grouped (Recover, Data and rules, Prove), with count badges where a person is needed (lines that need a person, lines held for data, disputes filed, data errors). You can drag places into your own order, or move them with Alt+↑ and Alt+↓; the order is kept in your browser.
- **Ask from anywhere.** The assistant opens as a slide-over from the top bar, so a question never takes you away from the line you are looking at.
- **Quality of use.** Skeleton loaders shaped like each page, so nothing jumps when data arrives; light and dark themes; keyboard access throughout; screen-reader labels; reduced motion respected; no scroll flicker.
- **Sign-in.** Email only in this prototype, with no password; in deployment, nginx adds a real sign-in in front.

### Pages

| Group | Page | What it shows and does |
| --- | --- | --- |
| Recover | **Overview** | KPI tiles (filed automatically, needs a person, review data, valid), each graded against a target and opening its list. Money by finding and by retailer. The run's nine steps with their timings. The statement's findings and planted cases, one click from their lines |
| | **KPIs** | Unearned deductions by retailer; promotion compliance by retailer and by month; sales uplift by promotion type and by deal; a retailer scorecard; the stores that miss the deal most often. Every chart has its numbers beside it and a table under it |
| | **Analyst queue** | Lines that need a person, each with the analyst brief written by the agent or the rules |
| | **Review data** | Lines held because they rest on bad data (when the quality gate is on) |
| | **All deductions** | All 600 lines, filterable by finding, route and retailer |
| | **Disputes** | Lines filed automatically, with their disputable amount and evidence |
| | **Agreements** | Every deal, with its amendments as chips. The panel shows the signed sentence, the effective terms (with what each amendment changed), the deductions that cite it, and any data issue on it |
| | *Deduction panel* | One line's story: where it went and why, each of the seven rule checks with the numbers behind it, the analyst brief, data-quality and sales flags, the deal's terms after amendments, and the visits |
| Data and rules | **Configure** | Upload a data folder, loose files or a .zip (up to 50 MB). Three progress bars track it: bytes sent, schema checks (all must pass, or nothing runs), and the nine-step run that starts on its own. **Connectors**: a folder, PostgreSQL, MySQL, SQL Server, Snowflake or BigQuery. Passwords stay on the server and never come back to the page |
| | **Store visits** | Visits checked against the till: a rep's note that contradicts the checkbox, "out of stock" while the products sold, and the sale price against the list price on price-cut deals. Each flagged visit shows what the rep reported, what doesn't add up, the evidence from the till, and the deductions on that deal and month. Also lists promoted products that sold nothing in a week |
| | **Data quality** | Issues per file, worst first, each with what it would do in the real world, and errors per file. **Run with the gate** and **Run without the gate** compare the two side by side |
| | **Rules** | The statement's seven finding rules (read-only, in the order they are checked), then the settings a business user needs, each with a plain hint: dispute limit, coverage, mechanic majority, out-of-stock maximum, matching method, injection guard, quality gate, AI agent and its case cap, and the chat's question limit, daily and monthly budget, rules first, FAQ count and answer cache. Values are validated on save and used by the next run |
| Prove | **Run pipeline** | Set up a run (fresh data or a folder, matching method, guard, dispute limit, rules or agent, model, gate, and the filtered slice), start it, and watch the nine steps finish one by one with the log. A run identical to the last one is not repeated: it offers **Run anyway**, served from the cache at $0 |
| | **Research & proof** | Matching methods compared on the same deductions: accuracy, latency, CPU, memory, model calls and cost. Where each method goes wrong, whether a better method catches what the others miss, the second-model judge, and the pass test against the answer key |
| | **AI metrics** | Today's and this month's AI budget; answers, p50/p95 latency, cache hit rate, model calls, tokens, cost, refused and ungrounded answers, the tools used, and recent answers with their trace |
| | **Playground** (Ask ShelfGuard) | See below |

### Ask ShelfGuard (the Playground)

- **Ready-made answers.** Ten FAQs, configurable, already answered from the data before you ask. They cover compliance, disputes, the analyst queue, over-fee retailers, amendments, AI cost, out-of-stock, store visits, retailer compliance, field executives and data quality. They are free, don't count against the limit, and stay pinned above the conversation.
- **Plain-language questions.** Answers come with text, a chart and a table when there are rows, and "Ask next" follow-ups.
- **Who answered.** Each answer is labelled: *FAQ*, *rules (sure, no model)*, *cache*, *agent* (the model), *rules because the AI budget is spent*, or refused by the guard.
- **"Not sure" instead of guessing.** When there is no data, the numbers can't be checked, or nothing matches, the answer says so, shows what it looked at, and suggests what to ask instead.
- **Question limit.** Each chat may ask a set number of questions (20 by default; set on the Rules page). The composer counts down and warns at the last one; a full chat shows a **cost receipt** of model calls, tokens and dollars.
- **"How this answer was worked out."** Shows the tools called with their arguments, where each number comes from, and what it cost.
- **History.** Past chats are kept in the browser. **New chat** starts a clean one.

---

## 2. The engine (backend)

Python 3.11, with plain functions and no agent framework. The parts are `blocks/` (pipeline steps), `shelfguard/` (shared logic), `shelfguard/assistant/` (chat), `contract/` (block contract, model adapters, store) and `demo/server.py` (API and app server).

### The pipeline: nine typed blocks

Every block has a typed input, output and settings, plus a manifest whose defaults are tested against the code.

| # | Block | What it does |
| --- | --- | --- |
| 1 | `load_sources` | Loads deductions, visits and weekly sales into clean tables |
| 2 | `read_agreements` | Reads each agreement, in any layout (tables, numbered terms or prose), and applies its amendments in order. A term missing from an amendment is taken from the base agreement |
| 3 | `check_data_quality` | Checks every table and document against the schema, including notes that contradict the checkbox |
| 4 | `build_graph` | Links store → retailer and cluster, and agreement → retailer, stores and products after amendments |
| 5 | `build_kpis` | Weekly sales of each deal's products in its shops, and the lift against the eight weeks before the deal |
| 6 | `match_deductions` | Matches each deduction note to the agreement it names, by id or promo code, or by retailer, stores and month when it names none |
| 7 | `check_proof` | Applies the seven finding rules in order; the AI analyst investigates the lines it can't file |
| 8 | `file_disputes` | Writes an evidence pack, filed automatically only when the line is invalid or partial and within the limit |
| 9 | `track_outcomes` | Records every finding, reason, amount, route and piece of evidence in `results.json` |

**The seven finding rules** come from the statement, are checked in this order, and have thresholds that are settings:

1. No agreement.
2. Duplicate.
3. Outside the agreement's dates.
4. Wrong stores.
5. Too few visits (insufficient evidence).
6. Below compliance.
7. Over the fee (partial).

Anything else is valid.

### Reading messy real-world data

- **Standard layer** (`standardize.py`). Reads dates in any written form, with day-first or month-first as a setting. Reads amounts in Rs, ₹, INR and lakh, with Indian digit grouping, and percentages in any form. An impossible date such as 30 Feb is reported, never guessed.
- **Agreements as they come.** Tables, numbered terms or prose; more than one mechanic per deal. Each term records which file set it.
- **Incomplete agreements.** One missing a needed term sends its deductions to REVIEW DATA. With a model, the missing term may be filled in only if the model points at the line that states it; the value is then re-read from that line by the same parsers.
- **Rep notes override the checkbox,** in English, Hinglish and Tamil-English ("display illa", "old rate"). A note can only remove compliance, never add it.
- **Data-quality scan.** It covers amendments with no base, reversed or impossible dates, stores of another retailer, duplicate or future visits, unknown shops and products in sales, negative units, and contradicting notes. The generator plants 32 such faults; each is reported with its real-world impact.
- **Quality gate (a setting, off by default).** When on, a line that rests on an error-level issue is held for review instead of being filed.
- **Raw silo exports, standardized when needed** (`shelfguard/ingest.py`, `ingest.enabled`). ERP masters, a finance claims export, the field app's visit log and distributors' daily bills each name and write things their own way. Each file is matched to a standard table and each column to a field: its own name, a name other systems use (Outlet Code, Claim No, MRP), a close name whose values fit (abbreviations such as Dt, Cd, Amt are read), or, only when allowed and approved, the model. Values become the standard: dates, money (whole rupees an int, paise kept to two places), Yes/No and OOS/Available as checkboxes, comma lists as pipes, "Nov-2025" as the claim period, and daily bills summed into Monday weeks. An empty checkbox stays empty, so the quality scan still finds it. A report lists every mapping with a raw and a standard sample value, every value it could not read, the schema checks and the quality scan. `make silos` writes such exports from `data/out`; `make ingest` turns them back, and the result equals `data/out` table for table.

### Matching, measured

| Method | Match | Cost | Note |
| --- | --- | --- | --- |
| literal | 95% | $0 | Misses codes split by a space or missing a hyphen |
| **normalized (chosen)** | **100%** | **$0** | Recovers every literal and fuzzy miss |
| fuzzy_basic (the first fuzzy) | 69% | $0 | Word overlap; guesses when the note names no code; would file earned lines |
| fuzzy (improved) | 100% | $0 | Reads lookalike letters, spaced and zero-padded codes, agreement numbers and serials; checks the deal against the stores and month |
| agentic | 100% | $0 on clean data | Rules and fuzzy answer for free; the model only for lines under 0.30 confidence, with approval |
| model on every line | 100% | ~16× cascade | Slow, and in 2 of 3 runs missed one line |
| cascade | 100% | $0.0016 | Rules first; the model sees only the ~8 uncertain lines |

Every miss is saved with its file and line. A second model judges the AI's misses (matcher wrong, key questionable, or text insufficient). The decision and its reasoning are in `research/decision_note.md`.

**Clumsy data** (`make clumsy`: references garbled the way scans and hurried typing do, rep notes in abbreviations, typos and Hinglish, on top of `data/out`; settings in `data/generator.yaml`). Right means the binding rule's answer on the clean data, so no answer key is read:

| Method | Right of 600 | Note |
| --- | --- | --- |
| literal | 570 | |
| normalized | 582 | Misses agreement numbers, spaced characters, lookalike letters, serials, scrambled codes |
| fuzzy_basic | 361 | |
| fuzzy (improved) | 595 | |
| agentic, free answers | 586 | The 14 it gets wrong are all among the 42 lines it would send to the model (with approval) |

**Agentic matching** (`shelfguard/match_router.py`, `matching.method: agentic`). Every line is read three ways for free, and how far they agree gives a confidence from 0 to 1 and the method that answers it: the rules, or fuzzy when it reads a garbled code surely. Lines under `matching.llm_threshold` (0.30, the lowest third) go to the model only when `matching.llm_approved` is on and the estimate is within `matching.llm_max_cost_usd`; otherwise their free answer stands and the run lists them with the estimated cost. Run pipeline shows the plan before anything is spent (`/api/match/plan`), and every line's routing is in `clean.match_routing`.

**Why each method fails, line by line** (`make method-examples` → `research/method_examples.md`, and on Research & proof). For literal, normalized, fuzzy_basic, fuzzy and agentic, on clean and clumsy data: the lines each gets wrong, grouped by what defeated it (a code with another separator, every character spaced, a lookalike letter, an agreement number, a serial, a scrambled code, no code), with real examples and the reason in words; and the model's own recorded misses. No model is called to make it.

### Where it is agentic, and where it deliberately isn't

- **Not agentic: the finding itself.** These are exact fraction comparisons, so they are right every time, free, and explainable to a retailer.
- **The analyst agent** (`check_proof`). For lines that can't be filed, capped at 12 per run, a tool loop decides what to read. Its tools are the deduction, the agreement after amendments, the visits, coverage, sales and data quality. It writes a brief with the next action. It can't change a finding; if it disagrees, it flags the line for the analyst.
- **The chat planner.** The model chooses from 30 bounded tools, with at most a set number of tool calls per question.
- **Without a model, everything still runs.** The analyst gets a rule-written brief, and the chat uses a keyword planner over the same tools.

### The assistant (`shelfguard/assistant/`)

How one question is handled:

```
guard → question limit → data (cached per version) → answer cache → AI budget
      → FAQ or rules-first (sure? answer free) → model plan (≤ N tools) → run tools
      → grounding check → "not sure" check → redact → record (memory, trace, cost)
```

- **30 tools in a registry.** 9 business tools, 11 technical tools and 10 that serve both. Each has typed arguments and a mode. The technical tools (rules in use, data lineage, techniques, security, model cost) are reachable through the API. `set_rule` is the only tool that writes, and it validates before writing `rules.yaml`.
- **Read-only SQL** over DuckDB (`query_data`). One SELECT only, with no file or network access and locked settings; 5-second timeout, 200 rows, 512 MB, 2 threads.
- **Retrieval (RAG)** over the agreements, the documentation and the block manifests. BM25 picks the top 20, a weighted re-ranker orders them (term coverage, exact id, title, proximity), and the model re-ranks the top 8 when one is on.
- **Memory** in SQLite: turns, a summary of older turns, remembered ids, an answer cache, metrics and trace spans.
- **Context window, shown.** Every answer says what it was given: how many recent turns of the window, whether older turns were summarised, what the chat remembers (the last retailer, store or deal), what the question names, and about how many tokens that is.
- **Reasoning steps, shown.** Every answer lists how it was reached: the question checked, what was read and remembered, why the rules or the model planned it, each tool run with its arguments and rows, the number check, and when it was unsure. The steps are built from what actually ran, never from the model's hidden reasoning, so they cannot claim a step that did not happen.
- **Tools for the new work:** `match_routing` (how a line is matched, how sure, and which lines need the model), `method_examples` (why each method fails) and `standardization_report` (how raw exports became the standard).
- **Rules first.** If the rules fully cover a question, it is answered with no model call. A question with words the rules don't cover goes to the model.
- **Grounding.** Every number in a model answer must appear in a tool result; otherwise the tool's own text is shown and the event is logged.
- **Versioned.** Each answer carries the prompt, tool, rules and data versions; the cache keys use them, so a change invalidates old answers.

### Cost governance

| Control | Default | Where |
| --- | --- | --- |
| Spending cap per pipeline run | $2.00 | `MODEL_BUDGET_USD` |
| Daily and monthly AI budget for the chat | $1 / $20 | Rules page. Past the cap, the rules keep answering for free |
| Questions per chat | 20 | Rules page; FAQs are exempt |
| Ready-made answers | 10 | Rules page |
| Rules first | on | Rules page |
| Model answer cache | on | `runs/model_cache.sqlite`; a rerun on unchanged data costs $0 |
| Chat answer cache | 24 h | Keyed by question, data version and rules version |
| No repeat runs | on | An identical run isn't started again |
| A model per task | – | `AGENT_`, `MATCH_`, `CHAT_` and `JUDGE_` prefixes pick a cheaper deployment per task |
| Token thrift | – | Compact CSV rows, a cap on rows sent to the model, batches of 10 lines, and asking only for missing terms. Cascade uses 11.6k input tokens; the model on every line uses 113k |

### Security

- **The answer key is never read.** The store refuses `_key/`, the chat refuses to discuss it, and only the scorer reads it.
- **Blocks are sandboxed by the contract.** They have no network, database or environment access; tests check their imports.
- **Credentials** live only in `.env`, which git ignores and only one function reads. Connector passwords stay on the server.
- **Writes need approval.** Every run is a dry run unless approved, and automatic filing is capped at ₹2,00,000.
- **Prompt-injection guard** on reference text. The AI matcher may return only the retailer's own agreement ids.
- **Chat input guard.** It refuses overlong questions, secrets, injection phrasing, paths and destructive verbs. Arguments are checked against id formats.
- **Output redaction** of anything that looks like a key.
- **Deployment.** The app listens on 127.0.0.1 only, behind nginx with HTTPS and a sign-in, under a hardened systemd service.

### Data in and out

- **Upload** a folder, files or a .zip. It is schema-checked against `data/SCHEMA.md` before anything runs.
- **Connectors.** A folder, PostgreSQL, MySQL, SQL Server, Snowflake or BigQuery. Database drivers are installed only when needed, so the default install stays light.
- **Filtered runs.** Every finding depends only on one retailer and one month, so a run, a page or a question on a slice gives exactly the answer the whole data would. An index by retailer and month reads only the buckets needed.
- **Raw exports** from silos, standardized first (above): a run source of its own, and a report on Configure.
- **Synthetic data generator** driven by `data/generator.yaml`. The same seed gives the same files, with 32 planted faults chosen so they can't change the scored answers.

### The API (`demo/server.py`)

| | Endpoints |
| --- | --- |
| Health | `GET /api/health` |
| Results | `/api/overview`, `/api/deductions[/<id>]`, `/api/agreements[/<id>]`, `/api/kpis`, `/api/visits`, `/api/quality`, `/api/retailers`, `/api/scope` |
| Proof | `/api/benchmark`, `/api/misses`, `/api/pipeline`, `/api/metrics`, `/api/trace/<id>` |
| Chat | `POST /api/chat`, `/api/faq`, `/api/chat/session` |
| Settings and runs | `GET/POST /api/rules`, `/api/config`, `POST /api/run`, `/api/job` |
| Data | `POST /api/upload`, `/api/connectors[/<action>]` |

`--ui` serves the built app from the same process, with long-lived caching for its assets.

---

## 3. Engineering quality

| | |
| --- | --- |
| Tests | 343, all runnable with no model (`FakeModel`). They include contract tests over every block and 32 hand-written cases |
| Checks | `make check`: ruff format, ruff lint, strict mypy, pytest. The frontend has strict TypeScript |
| Observability | A run record per pipeline run (`runs/*.json`), spend per run (`runs/spend.csv`), and a trace id with timed spans on every chat answer |
| Resilience | A model error falls back to the rules; a spent budget stops the run and reports it; bad settings are refused with a message; a failed step still writes partial results |
| Performance | Sales are summarised in DuckDB. Indexing the visits cut a lookup from 153 ms to 0.15 ms. The chat's first answer dropped from 22 s to 2.8 s, the quality page from 6 s to 0.66 s, and cache hits take under 10 ms |
| Reproducibility | A seeded generator, `uv.lock` and `package-lock.json` |
| Documentation | `docs/RUN_AND_DEPLOY.md`, `docs/CHECKLIST.md`, `docs/AI_ENGINEERING.md`, `docs/SECURITY.md`, `docs/PROMOPE_REVIEW.md`, `research/decision_note.md`, and a PDF user guide |
