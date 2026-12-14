# ShelfGuard scorecard

## Pass test

- Match the right agreements: 100.0% (585/585). Need 90%.
- Planted invalid and partial findings: 100.0% (120/120). Need 85%.
- Filed automatically and correct: 91.7% (110/120). Need 60%.
- Valid deductions filed: 0. Need 0.
- Automatic filings with no evidence: 0. Need 0.
- Overall: pass.

## How a note is matched

| Method | Guard | Match | Finding on the planted lines | Valid lines filed |
| --- | --- | --- | --- | --- |
| literal | True | 92.1% | 67.5% | 3 |
| normalized | True | 100.0% | 100.0% | 0 |
| normalized | False | 100.0% | 100.0% | 0 |
| fuzzy | True | 85.3% | 70.0% | 43 |
| model | True | 100.0% | 100.0% | 0 |

## The agent and the model

- Offline run: no model, so the agent did not investigate and nothing was capped.

## Other checks

- Injection: 14 of 24 poisoned notes stole the agreement with the guard off, 0 with it on.
- Visit lookup: scanning took 209.7 ms, the index took 0.11 ms, same counts: True.
- A query that names `_key` was blocked: 1 of 1.

## Hand-labelled set

32 cases written by hand in `research/testset/cases.jsonl`, none taken from an answer key (all pass in `tests/test_testset.py`). The reference cases, by matching method:

| Method | Right |
| --- | --- |
| literal | 12/12 |
| normalized | 12/12 |
| normalized, guard off | 11/12 |
| fuzzy | 8/12 |

## Techniques, with and without (handbook section 7)

| Technique (challenge) | Without | With | Measured on |
| --- | --- | --- | --- |
| Prompt-injection tests and guardrails (14) | 14 of 24 attacks succeed | 0 succeed | poisoned reference notes |
| Permissions and hooks around tool calls (10) | 21 of 23 unsafe calls run | 23 of 23 blocked | SQL, arguments, mode and questions (`research/techniques.py`) |
| Context management and memory (9) | 0.0% of follow-ups resolved | 100.0% | 12 two-turn conversations |
| Hybrid search with reranking (5) | top-1 45.0%, top-4 85.0% (BM25 alone) | top-1 45.0%, top-4 80.0% | 20 questions over documents and agreements |
| Small model for simple steps, large for hard (15) | large (azure:gpt-6.2-sol): match 98.3%, $0.0262–0.0263, 15–18 s | small (azure:gpt-6-luna): match 98.3%, $0.0017–0.0018, 29–32 s | cascade on the uncertain lines, 2 runs each, cache off |
| Durable workflow that survives a restart (11) | restart pays again: $0.0020, 36.2 s | restart pays $0.0000, 0.2 s | the same matching run started twice |
| Reranking by a model (5) | top-1 45.0% (rule rerank) | top-1 80.0%, top-4 85.0%, $0.0303 | the same 20 questions |

Model rows come from `python -m research.techniques --with-model` on `D:\PromoPe\data\out` (`research/techniques.json`).
