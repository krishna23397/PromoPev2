# research/testset/

A small, fixed set of cases you check by hand: the examples you show the judges and
the tricky cases you want every version of your blocks to get right.

- Keep it small (20 to 200 cases) and commit it. JSON lines or CSV, one case per line.
- Each case has the input, the expected answer and a short `why` (what makes it hard).
- Include the traps: negations, decoys, missing data, ambiguous cases.
- Do not tune on it and then report it as your score. Report the score on freshly
  generated data (`make data SEED=<new>`, `make eval`) and say which seeds you used.

Example (`themes.jsonl`):

```json
{"text": "No defects at all, very happy.", "expected": "praise", "why": "negation of a defect keyword"}
{"text": "It gave me a jolt when I touched it.", "expected": "safety", "why": "no safety keyword"}
```

## ShelfGuard's set: `cases.jsonl`

32 cases written by hand (none taken from an answer key), run by
`tests/test_testset.py` on every `make check`:

- `reference`: a deduction's reference text and the deals it must match: every
  spelling of a promo code, a code of another retailer, a named deal that does
  not exist, an injection sentence, and lines with no code at all.
- `term`: one agreement line and the canonical term it must give: fees in Rs., ₹,
  INR and lakh; thresholds against shelf share; month-only and day-first dates; a
  30 February that must stay unread; a signing date that is not the period; a
  cluster; mechanics said in other words, and two mechanics in one line.
- `visit`: a visit and whether it shows the mechanic and counts as out of stock:
  notes that take a ticked box back (English and Tanglish), a happy note that must
  not tick an empty box, a note reporting an empty shelf.
