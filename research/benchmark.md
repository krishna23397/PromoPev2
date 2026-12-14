# Which matching technique is best

600 deductions from `D:\PromoPe\data\out`. Model: azure:gpt-6-luna. Machine: Python 3.12.10, 8 CPUs.

| Method | Match | Finding | Valid filed | Pass | Wall s | CPU s | CPU % | Peak MB | ms/line | Model calls | Tokens in/out | Cost $ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| exact (literal) | 96.4% | 81.7% | 0 | no | 0.5035 | 0.5 | 99.3 | 0.07 | 0.839 | 0 | 0/0 | 0.0 |
| normalized (chosen) | 100.0% | 98.3% | 0 | yes | 0.496 | 0.4844 | 97.7 | 0.07 | 0.827 | 0 | 0/0 | 0.0 |
| normalized, guard off | 100.0% | 98.3% | 0 | yes | 0.4966 | 0.4844 | 97.5 | 0.07 | 0.828 | 0 | 0/0 | 0.0 |
| fuzzy | 69.7% | 72.5% | 124 | no | 0.4638 | 0.4688 | 101.1 | 0.05 | 0.773 | 0 | 0/0 | 0.0 |
| llm (every line) | 99.8% | 98.3% | 0 | yes | 426.136 | 3.6406 | 0.9 | 5.22 | 710.227 | 65 | 114901/28444 | 0.02571 |
| cascade (rule, then llm) | 100.0% | 98.3% | 0 | yes | 45.9829 | 1.1094 | 2.4 | 0.26 | 76.638 | 8 | 11560/858 | 0.001585 |

**Best: normalized (chosen)** (passes the test, most accurate, then guard on, then cheapest, then fastest).

## Repeat runs (model cache off)

The model methods were run again with the answer cache off, to show how much they vary.

| Run | Method | Match | Finding | Wall s | Tokens in/out | Cost $ |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | llm (every line) | 99.8% | 98.3% | 414.3974 | 113239/27697 | 0.025174 |
| 1 | cascade (rule, then llm) | 100.0% | 98.3% | 24.889 | 11560/854 | 0.001584 |
| 2 | llm (every line) | 100.0% | 98.3% | 406.3821 | 113239/28160 | 0.025402 |
| 2 | cascade (rule, then llm) | 100.0% | 98.3% | 20.7338 | 11560/898 | 0.001606 |
| 3 | llm (every line) | 99.8% | 98.3% | 426.136 | 114901/28444 | 0.02571 |
| 3 | cascade (rule, then llm) | 100.0% | 98.3% | 45.9829 | 11560/858 | 0.001585 |

## How each method fails

- **exact (literal)** (21 lines): code split by a space or missing hyphen: 21
- **fuzzy** (187 lines): no code in the text; stores and month decide: 154, code split by a space or missing hyphen: 26, named a code the retailer does not have, still matched: 7
- **llm (every line)** (1 lines): no code in the text; stores and month decide: 1

Every miss is in `research/misses/<method>.jsonl` with its deductions.csv line, the reference text, the agreement files it should have matched, and what it matched.

## Does a model catch what exact and fuzzy miss?

- llm (every line) on exact (literal) misses: 21 of 21 recovered
- llm (every line) on fuzzy misses: 186 of 187 recovered
- cascade (rule, then llm) on exact (literal) misses: 21 of 21 recovered
- cascade (rule, then llm) on fuzzy misses: 187 of 187 recovered
- normalized on exact (literal) misses: 21 of 21 recovered
- normalized on fuzzy misses: 187 of 187 recovered

## Judge

A second model (azure:gpt-6.2-sol) judged the model's misses: 1 calls, $0.003544. Verdicts are in the misses files.
