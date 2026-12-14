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
| fuzzy | True | 69.7% | 72.5% | 124 |
| model | True | 100.0% | 98.3% | 0 |

## The agent and the model

- Offline run: no model, so the agent did not investigate and nothing was capped.

## Other checks

- Injection: 14 of 24 poisoned notes stole the agreement with the guard off, 0 with it on.
- Visit lookup: scanning took 151.8 ms, the index took 0.18 ms, same counts: True.
- A query that names `_key` was blocked: 1 of 1.
