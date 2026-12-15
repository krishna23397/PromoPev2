# demo/

## The ShelfGuard desk

```bash
make ui DATA_DIR=data/out     # open http://127.0.0.1:8765
```

- **Settings** sets up a run: a fresh seed (written to `data/demo/`) or any folder in the
  shared schema (for example the other team's data), the matching method, the injection
  guard, the auto-file limit, rules or agent with its caps, and whether the model from
  `.env` is used. **Run** repeats the last settings. Every run is a dry run.
- The strip under the header shows the pass test against the answer key, and
  **Got wrong** lists every line that differs from it. A folder with no `_key/` is run but
  not scored.
- The rail groups every outcome: filed, needs a person, left alone, tricky notes, and the
  planted traps from the answer key.
- A line shows the rule checks in order with the numbers behind each one, the deal terms
  after amendments (and which amendment changed them), the evidence, and that month's visits.
  Lines that need a person also show the analyst brief, any data-quality issue under them,
  and the sales-lift signals.
- **Data quality** lists every issue per file with its line, severity and real-world impact,
  and runs the pipeline with or without the gate. With the gate on, lines resting on bad data
  go to **REVIEW DATA** instead of being filed.
- **Technique** shows the benchmark: exact, fuzzy, and with a model, llm and cascade. It covers
  accuracy, latency, CPU, memory and cost per method, and how each one fails.
- **AI metrics** shows the chat's latency, cache hit rate, model calls, tokens, cost, and
  refused and ungrounded answers.
- **Ask ShelfGuard** is a chat with ready-made answers, charts, tables, the tools each
  answer called, and citations. Its technical mode (`"mode": "inspect"` on `POST /api/chat`)
  answers how it is built and can change a rule (`set data_quality.gate true`); the app
  changes rules on the **Rules** page. Tick **model** to plan with the model from `.env`;
  without it, a keyword planner answers with zero model calls.
- Settings in `usecase/rules.yaml` are applied to every run from the desk.

Anything that helps you show your use case: a Streamlit or Gradio app, a notebook,
slides, a script that replays a run record, an agent framework (LangChain, CrewAI,
LangGraph, and so on).

Rules:

- **Anything goes here, and only here.** Frameworks and UI libraries may be used in
  `demo/` but never in `blocks/` or `contract/`.
- **Nothing here is plugged into the product.** Only `blocks/` is. If the demo needs
  logic that matters, put it in a block and call the block from the demo.
- Call your use case the same way the runner does, so the demo shows the real thing:

```python
from pathlib import Path
from usecase.run import run_usecase

result = run_usecase(Path("usecase/usecase.yaml"), approve="auto")  # dry run
for step_id, output in result.outputs.items():
    print(step_id, output.model_dump_json(indent=2)[:500])
```

- `make demo` is a dry run: approval steps are shown and recorded as "pending
  approval", nothing is written. To show a real approval, run
  `uv run python -m usecase.run usecase/usecase.yaml --no-dry-run --approve ask`.
- Add your demo's extra packages with `uv add --group demo <package>` so they stay
  out of the main dependencies.
- `demo/` is not linted, type-checked or tested by `make check`.
