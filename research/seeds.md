# Fresh seeds and a run without the answer key

Written by `python -m research.seeds`, offline (no model). Each seed is new data from `data/generate.py`; the system was not tuned on it. Pass needs match 90%, finding 85%, filed automatically 60%, no valid line filed, no filing without evidence.

| Seed | Match | Finding | Filed automatically | Valid filed | No evidence | Pass | make data s | make eval s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026 | 100.0% | 100.0% | 87.5% | 0 | 0 | yes | 3.7 | 8.4 |
| 31337 | 100.0% | 100.0% | 87.5% | 0 | 0 | yes | 3.7 | 8.2 |
| 4242 | 100.0% | 100.0% | 87.5% | 0 | 0 | yes | 3.2 | 8.6 |

Average: match 100.0%, finding 100.0%, filed automatically 87.5%; passed 3 of 3.

## Without `_key/` (how the judges run it)

Seed 2026 with `_key/` deleted: results.json written: yes; complete: True; 600 deduction records; errors: 0; scoring skipped: yes.
