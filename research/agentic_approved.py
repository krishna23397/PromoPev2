"""Agentic matching with the model approved, on the clumsy data: one recorded run.

The router (shelfguard/match_router.py) answers every line it can for free and picks
the lines under the confidence threshold (matching.llm_threshold, 0.3). This script
is the approval: it sends only those lines to the model from .env, once, and records
the answers in research/agentic_approved_clumsy.json. research/method_examples.py then
scores "agentic + model (approved)" from that record, without calling a model again.

    python -m uv run --env-file .env python research/agentic_approved.py
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from contract.model import make_model  # noqa: E402
from shelfguard.agreements import load_agreements  # noqa: E402
from shelfguard.csvdata import load_deductions, read_rows  # noqa: E402
from shelfguard.llm_match import llm_match  # noqa: E402
from shelfguard.match_router import route_all  # noqa: E402

RECORD = HERE / "agentic_approved_clumsy.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "clumsy")
    parser.add_argument("--out", type=Path, default=RECORD)
    args = parser.parse_args(argv)
    agreements = load_agreements(
        args.data / "agreements", read_rows(args.data / "stores.csv")
    )
    deductions = load_deductions(args.data / "deductions.csv")
    routes = route_all(deductions, agreements)
    base = {route.deduction_id: list(route.answer) for route in routes}
    unsure = [route.deduction_id for route in routes if route.needs_model]
    started = time.perf_counter()
    result = llm_match(
        deductions,
        agreements,
        make_model(role="match"),
        method="agentic",
        only=unsure,
        base=base,
    )
    stats = result.stats.as_dict()
    record = {
        "data": "clumsy",
        "approved": True,
        "threshold_lines": len(unsure),
        "sent": result.sent,
        "matches": result.matches,
        "model_answers": result.model_answers,
        "seconds": round(time.perf_counter() - started, 1),
        "calls": stats.get("calls", 0),
        "cost_usd": round(float(stats.get("cost_usd", 0.0)), 6),
        "input_tokens": stats.get("input_tokens", 0),
        "output_tokens": stats.get("output_tokens", 0),
    }
    args.out.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(
        f"sent {len(result.sent)} of {len(unsure)} unsure lines in {record['calls']} calls, "
        f"${record['cost_usd']}, {record['seconds']} s -> {args.out.name}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
