"""Ask ShelfGuard (business questions) and Inspect ShelfGuard (how the solution works).

Plain functions, no agent framework:

  guard.py     input, tool-argument and output guardrails
  data.py      the tables, loaded once per data version
  rag.py       retrieval over agreements and docs, with a re-ranking stage
  tools.py     the tool registry: every tool, its mode, its arguments, its bounds
  planner.py   picks tools: a model when one is configured, else a rule planner
  memory.py    sqlite memory: turns, summaries, the entities a follow-up refers to
  telemetry.py cache, metrics and trace spans
  engine.py    answer(): guard -> cache -> plan -> tools -> compose -> guard -> log
"""

from shelfguard.assistant.engine import answer

__all__ = ["answer"]
