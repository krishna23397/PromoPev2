# PromoPe review: ShelfGuard against the checklist

ShelfGuard reads promotion deductions taken by retailers, checks each one against the signed agreement and the store visits, and disputes the ones that were not earned. This note answers the review agenda. Every number below comes from the current data in `data/out` (600 deductions, 175 agreements), run offline with `python -m research.eval --data-dir data/out --offline`.

## 1. Have the mandatory requirements been met?

| Requirement | Where it lives | How to see it |
| --- | --- | --- |
| Rules are parameters, for the logic and for the data | `usecase/rules.yaml` (finding logic, matching, quality gate, agent caps, chat). `data/generator.yaml` (limit, as-of date, field executives, every planted fault) | `python -m shelfguard.rules_config show`, the **Rules** page, or ask the technical assistant (`POST /api/chat` with `"mode": "inspect"`) "what rules is this running on" |
| Exact, fuzzy and LLM matching compared | `research/benchmark.py`: literal, normalized, normalized with the guard off, fuzzy, LLM on every line, cascade (rule first, LLM only on uncertain lines) | `research/benchmark.md`, and the desk's **Technique** panel |
| Every miss captured with file and line | `research/misses/<method>.jsonl`: the deductions.csv line number, the reference text, the expected and returned agreement ids, the agreement files, and a failure mode | `research/misses/summary.json` |
| LLM misses judged by a second model | `shelfguard/llm_judge.py` labels each miss `matcher_wrong`, `key_questionable` or `text_insufficient`. Set `JUDGE_MODEL_PROVIDER` to use a different model from the matcher | `python -m research.benchmark --with-model` |
| Accuracy, latency, cost and CPU per method | wall time, CPU seconds, CPU %, peak memory (tracemalloc), ms per line, model calls, tokens, USD | `research/benchmark.md` |
| Planted contradictory and wrong data | `data/quality_plants.py`, 32 plants across agreements, amendments, visits and sales. Each is chosen so that the scored findings cannot change. The generator checks this | `data/out/_key/quality_key.json` (the generator's own record, never read by the system) |
| Is all the data connected? | `data_lineage` tool: which file feeds which block, and the joins (deduction → agreement → stores → visits → rep; sales → store and product) | The technical assistant (`POST /api/chat` with `"mode": "inspect"`): "Is all the data connected correctly?" |
| How weekly sales are used (mandatory) | `build_kpis` computes the lift against 8 baseline weeks per deal and per shop. `check_proof` turns it into signals (`sales_contradict_visits`, `no_sales_lift`) and adds it to the analyst brief. Sales never decide a finding | The technical assistant (`POST /api/chat` with `"mode": "inspect"`): "How is weekly sales data used?" |
| Security policies | `docs/SECURITY.md` | The technical assistant (`POST /api/chat` with `"mode": "inspect"`): "What are the security policies?" |
| Data quarantine, parameterized, all allowed by default | `data_quality.gate: false` by default. When on, any deduction that rests on an error-level issue goes to **REVIEW DATA** instead of being filed | the desk's **Data quality** panel has "Run with the gate" and "Run without the gate" |

Rep notes in local language (Hinglish and Tamil-English, for example "display illa", "old rate") are read through the phrase lists in `usecase/rules.yaml`. Notes can only take compliance away, never add it.

### Data quality on the current data

On the current data (`data/out`), `check_data_quality` finds 4 issues, all at info level: visit notes that contradict the ticked box (for example "display not put" with the display box ticked). The note wins, as the statement says. All 175 agreements are read whole, so nothing is held for REVIEW DATA. The checks for the other faults (amendments with no base agreement, reversed or impossible dates, stores owned by another retailer, duplicate or future visits, unknown shops and products in sales, negative units) are in `shelfguard/quality.py` and are tested in `tests/`.

With the gate off, the eval passes: match 100%, finding 98.3%, filed automatically 86.7%, no valid lines filed.

## 2. Where is it truly agentic? (the wire case)

**The decision on a deduction is deliberately not agentic.** Whether a deduction is earned follows fixed rules from the statement: coverage of at least half the stores, more than half the visits showing the mechanic, no more than half out of stock, the fee cap, and duplicates. Those are exact fraction comparisons in `shelfguard/rules.py`. Plain Python gets them right 100% of the time, for free, in under 0.1 s for 600 lines, and the result is explainable to a retailer. A model there would add cost, variance and a new failure mode. A trained ML classifier would need labelled disputes nobody has, and still could not cite which visit failed which clause. So the wire case runs in both directions: the rules stay as Python, and the agent goes where Python runs out.

The agent works where a person would otherwise open five files:

1. **The analyst investigation (`check_proof`, `agent.enabled`).** About 40 lines cannot be filed automatically: no agreement, too little evidence, or over the ₹2,00,000 limit. For each one (capped at `agent.case_cap`, 12 by default), an agent with a tool loop decides what to look at. Its tools are `get_deduction`, `get_agreement` (terms after amendments), `get_visits`, `compute_coverage`, `get_sales` and `get_data_quality`. It reads across deductions.csv, the agreement and amendment files, visits.csv, sales_weekly.csv and the quality scan, then writes a brief with the next action. It cannot change the rule's finding. If it disagrees, the line gets an `agent_disagrees` signal for the analyst. Python can't do this step because the question differs from case to case: an unknown code may be a typo for another promotion, a missing month of visits may come down to one rep, and a sales spike may contradict the visits. A fixed script would have to anticipate every path.
2. **Ask ShelfGuard** (and its technical mode, `inspect`, in the API). Open questions in plain language ("retailers with a partial dispute amount", "which amendments lack mandatory fields") are mapped to a registry of 27 bounded tools, including a read-only SQL tool over DuckDB. With a model configured, the model plans which tools to call (up to `chat.max_tool_calls`) and writes the answer. Every number it writes must appear in a tool result, or the answer is replaced by the tool's own text.
3. **The cascade matcher (`matching.method: cascade`).** The rule matches every line. The model sees only the lines the rule flags as uncertain: no code, an unknown code, several codes, or a store and month that disagree. It cannot override the rule unless `llm_can_override` is set.

Without a model, every part still runs: the analyst gets a rule-written brief, and the chat uses a deterministic keyword planner over the same tools.

## 3. Method comparison: can the LLM catch what exact and fuzzy miss?

| Method | Match | Finding | Valid filed | Pass | Wall s | Cost |
| --- | --- | --- | --- | --- | --- | --- |
| exact (literal) | 96.4% | 81.7% | 0 | no | 0.50 | $0 |
| **normalized (chosen)** | **100%** | **98.3%** | **0** | **yes** | 0.50 | $0 |
| normalized, guard off | 100% | 98.3% | 0 | yes | 0.50 | $0 |
| fuzzy | 69.7% | 72.5% | 124 | no | 0.46 | $0 |
| llm, every line (3 runs) | 99.8–100% | 98.3% | 0 | yes | 406–426 | $0.025 |
| cascade (3 runs) | 100% | 98.3% | 0 | yes | 21–46 | $0.0016 |

- Literal misses 21 lines, all because the code is split by a space or has no hyphen.
- Fuzzy misses 187: on 154 lines the text names no code, so the stores and month should decide, and fuzzy guesses instead. It would file 124 earned deductions.
- The model on every line recovers all 21 literal misses and 186 of 187 fuzzy misses, but it costs 16 times more than cascade and in 2 of 3 runs missed one line.
- Normalized recovers every literal and fuzzy miss at no cost.

The model's binding rules are in the prompt (`shelfguard/llm_match.py`, prompt `match-v3`). Lines are batched 10 per call per retailer. Any agreement id that is not one of that retailer's is thrown out. The model's misses then go to the judge.

**Justification of the best approach:** normalized exact keys pass at the highest accuracy, with zero cost, zero variance and the lowest CPU time. A model is held back for the uncertain tail (cascade), where it can only add information, never cost a correct match.

## 4. AI engineering practices

See `docs/AI_ENGINEERING.md`. In short: memory in sqlite; BM25 retrieval with a rerank (plus an optional model rerank); a guard on input, tool arguments and output; a grounding check; a model that is never called per line item; compact context; a metrics dashboard; two cache layers; a tool registry with read and write boundaries per mode; versioned prompts, tools, rules and data; and no agent framework.

## 5. Best engineering practices

- **One contract.** Every step is a block with typed input, output and settings, plus a manifest whose defaults are tested against the code (`tests/test_contract.py`).
- **Dry run by default.** Nothing leaves a run until a person approves it.
- **Tests without a model.** `FakeModel` drives the agent, the LLM matcher, the judge and the chat planner. There are 282 tests, including 32 hand-written cases.
- **`make check`.** ruff format, ruff lint, strict mypy and pytest all pass.
- **Measure, then decide.** Every method stays in the benchmark. The decision is in `research/decision_note.md`.
- **Configuration is validated.** A bad value in rules.yaml is refused with a message, both on load and on `set`.
- **Run records.** Every run writes `runs/<timestamp>.json` with reads, writes, model calls, tokens and cost.
- **Reproducible data.** The same seed gives the same files. The generator checks that the planted faults cannot change the scored answers.

## 6. Business value

- **Money recovered.** On the current data, 105 unearned deductions worth ₹92,44,338 are filed automatically, with the evidence pack attached. 39 more go to an analyst with a brief, rather than a blank screen.
- **No false disputes.** Zero earned deductions are filed. A false dispute costs the relationship with the retailer, which is worth more than any single claim.
- **Time.** All 600 lines are checked in a few seconds, most of it reading 753,000 sales rows. A deduction analyst typically spends 15 to 30 minutes per line opening the agreement, the amendments and the visit sheets.
- **Field accountability.** Field executives are ranked on complete visit records and notes that agree with the checkbox. Shops that are out of stock most often, and stores below compliance, are visible per retailer.
- **Trust in the data.** Bad agreements and bad visits are found before they become a rejected dispute. The gate lets finance choose between speed and caution with one switch.
- **Low cost.** The production path makes no model calls. A model is used only where a person would otherwise read across files, and its cost is capped per run.
