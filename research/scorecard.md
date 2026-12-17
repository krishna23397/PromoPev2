# ShelfGuard scorecard

## Pass test

- Match the right agreements: 100.0% (585/585). Need 90%.
- Planted invalid and partial findings: 98.3% (118/120). Need 85%.
- Filed automatically and correct: 86.7% (104/120). Need 60%.
- Valid deductions filed: 0. Need 0.
- Automatic filings with no evidence: 0. Need 0.
- Overall: pass.

## How a note is matched

| Method | Guard | Match | Finding on the planted lines | Valid lines filed |
| --- | --- | --- | --- | --- |
| literal | True | 96.4% | 81.7% | 0 |
| normalized | True | 100.0% | 98.3% | 0 |
| normalized | False | 100.0% | 98.3% | 0 |
| fuzzy | True | 100.0% | 98.3% | 0 |
| fuzzy_basic | True | 69.7% | 72.5% | 124 |
| model | True | 100.0% | 98.3% | 0 |

## The agent and the model

- Offline run: no model, so the agent did not investigate and nothing was capped.

## Other checks

- Injection: 14 of 24 poisoned notes stole the agreement with the guard off, 0 with it on.
- Visit lookup: scanning took 157.5 ms, the index took 0.24 ms, same counts: True.
- A query that names `_key` was blocked: 1 of 1.

## Hand-labelled set

32 cases written by hand in `research/testset/cases.jsonl`, none taken from an answer key (all pass in `tests/test_testset.py`). The reference cases, by matching method:

| Method | Right |
| --- | --- |
| literal | 12/12 |
| normalized | 12/12 |
| normalized, guard off | 11/12 |
| fuzzy | 10/12 |
| fuzzy_basic | 8/12 |

## Techniques, with and without (handbook section 7)

| Technique (challenge) | Without | With | Measured on |
| --- | --- | --- | --- |
| Prompt-injection tests and guardrails (14) | 14 of 24 attacks succeed | 0 succeed | poisoned reference notes |
| Permissions and hooks around tool calls (10) | 21 of 23 unsafe calls run | 23 of 23 blocked | SQL, arguments, mode and questions (`research/techniques.py`) |
| Context management and memory (9) | 0.0% of follow-ups resolved | 100.0% | 12 two-turn conversations |
| Hybrid search with reranking (5) | top-1 78.0%, top-4 92.0% (BM25 alone) | top-1 78.0%, top-4 90.0% | 50 questions over documents and agreements |
| Small model for simple steps, large for hard (15) | large (azure:gpt-6.2-sol): match 98.3%, $0.0262–0.0263, 15–18 s | small (azure:gpt-6-luna): match 98.3%, $0.0017–0.0018, 29–32 s | cascade on the uncertain lines, 2 runs each, cache off |
| Durable workflow that survives a restart (11) | restart pays again: $0.0020, 36.2 s | restart pays $0.0000, 0.2 s | the same matching run started twice |
| Reranking by a model (5) | top-1 45.0% (rule rerank) | top-1 80.0%, top-4 85.0%, $0.0303 | the same 20 questions |

Model rows come from `python -m research.techniques --with-model` on `data/out` (`research/techniques.json`).
