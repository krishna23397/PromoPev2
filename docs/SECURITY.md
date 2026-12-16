# ShelfGuard security policies

## The answer key is never read

- The store refuses any path under `_key/` (`contract/store.py`).
- The chat guard refuses any question that mentions `_key` or "answer key" before any data is loaded.
- The judge and the benchmark read the key only in `research/`, which is the scoring harness, never a block.

## Blocks are sandboxed by the contract

- A block gets everything through `ctx`. It does not open a network connection, a database connection or the environment.
- The contract tests check imports: no `requests`, `httpx`, `sqlite3`, `duckdb`, model SDKs or agent frameworks in `blocks/`.
- Only `contract/model.py:make_model()` reads model credentials. Credentials live in `.env`, which git ignores.

## Writes need approval

- Every run is a dry run unless `--no-dry-run` is passed. Dispute packs are recorded as planned and not written.
- Automatic filing is capped at `auto_file_limit_inr` (₹2,00,000). Anything above it goes to a person.
- With `data_quality.gate: true`, a line that rests on bad data goes to REVIEW DATA and is never filed.

## Prompt injection

- Reference text is untrusted. A sentence that tells the reader to ignore instructions, mark the line valid, or match another agreement is removed before codes are read (`findings.injection_patterns`). On 24 poisoned lines, the guard stopped all 14 attacks that worked with it off.
- The LLM matcher may only return agreement ids that belong to the line's retailer. Any other id is discarded and counted.
- The analyst agent cannot change a finding. It can only add a brief and a disagreement flag.
- When the model reads a missing agreement term (`shelfguard/llm_extract.py`), it must name a line that exists in the document. The value is then read from that line by the same parsers the rules use; a model value the line does not carry is thrown away. If nothing usable is found, the deductions on that agreement go to REVIEW DATA.

## The chat (Ask ShelfGuard, and its technical mode in the API)

| Layer | What it does |
| --- | --- |
| Input guard | Refuses questions over `chat.max_question_chars`, questions about the key, secrets or credentials, prompt-injection phrasing, file paths outside the data, and destructive verbs (drop, delete, truncate) |
| Tool registry | 30 tools, each marked `ask`, `inspect` or both. The model cannot call a tool outside its mode |
| One writer | `set_rule` is the only tool that writes. It is in `inspect` mode only (the API, not the app's chat), it validates the key and the value, and it writes only `usecase/rules.yaml` |
| Argument checks | IDs must match their format (`A000` or `A0000`, `S000`, `R00`, `D000`, `FE00`, `YYYY-MM`). Text arguments are capped in length (a SQL query at 2,000 characters). Text arguments that look like an attack are dropped |
| File allow-list | Tools read only the data files listed in `ALLOWED_FILES` |
| Read-only SQL | `query_data` (`shelfguard/assistant/sql.py`) accepts exactly one SELECT statement. DuckDB runs with file and network access off and its settings locked, so a query cannot read a file, load an extension or change a limit. The `_key` folder is refused by name. Each query stops after 5 s, returns at most 200 rows, and uses at most 512 MB and 2 threads |
| Grounding | Every number in a model's answer must appear in a tool result. If not, the answer is replaced by the tool's own text and the event is logged |
| Output redaction | Anything that looks like an API key or secret is masked before it is returned |
| Budget | `MODEL_BUDGET_USD` caps model spend per run. The chat uses at most `chat.max_tool_calls` steps per question |
| Audit | Every answer is stored in `research/promo_memory.sqlite` with its trace: spans, tools, guard events, cost |

## Data handling

- The data is synthetic. No real retailer, shop or person is named.
- The memory file holds questions and answers only, and can be deleted at any time.
- The desk listens on `127.0.0.1` only.
