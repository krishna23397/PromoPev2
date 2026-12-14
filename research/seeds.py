"""The judges' run, rehearsed: fresh seeds, and a folder with no answer key.

python -m research.seeds                     # seeds 2026 31337 4242, offline
python -m research.seeds --seeds 7 8 9

For each seed: make data into a scratch folder, run the use case unattended, score it.
Then the first seed again with _key/ removed: results.json must still be written and
scoring skipped. Writes research/seeds.md.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from research.eval import evaluate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FRESH = (2026, 31337, 4242)


def _generate(seed: int, out: Path) -> float:
    started = time.perf_counter()
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "data" / "generate.py"),
            "--seed",
            str(seed),
            "--out",
            str(out),
        ],
        check=True,
        capture_output=True,
    )
    return time.perf_counter() - started


def run(seeds: tuple[int, ...]) -> dict[str, Any]:
    scratch = Path(tempfile.mkdtemp(prefix="sg-seeds-"))
    rows: list[dict[str, Any]] = []
    try:
        for seed in seeds:
            folder = scratch / f"seed{seed}"
            made = _generate(seed, folder)
            started = time.perf_counter()
            scored = evaluate(
                folder,
                offline=True,
                results_path=scratch / f"results{seed}.json",
                card=False,
            )
            rows.append(
                {
                    "seed": seed,
                    "generate_s": round(made, 1),
                    "eval_s": round(time.perf_counter() - started, 1),
                    **(scored or {}),
                }
            )
        # The judges remove _key/ before they run the system.
        bare = scratch / f"seed{seeds[0]}"
        shutil.rmtree(bare / "_key")
        results = scratch / "results_no_key.json"
        scored = evaluate(bare, offline=True, results_path=results, card=False)
        written = json.loads(results.read_text(encoding="utf-8"))
        no_key = {
            "seed": seeds[0],
            "scored": scored is not None,
            "results_written": results.exists(),
            "complete": written.get("complete"),
            "records": len((written.get("records") or {}).get("deductions") or []),
            "errors": written.get("errors") or [],
        }
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    report = {"seeds": rows, "no_key": no_key}
    (HERE / "seeds.md").write_text(render(report), encoding="utf-8")
    return report


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Fresh seeds and a run without the answer key",
        "",
        "Written by `python -m research.seeds`, offline (no model). Each seed is new data from "
        "`data/generate.py`; the system was not tuned on it. Pass needs match 90%, finding 85%, "
        "filed automatically 60%, no valid line filed, no filing without evidence.",
        "",
        "| Seed | Match | Finding | Filed automatically | Valid filed | No evidence | Pass | make data s | make eval s |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in report["seeds"]:
        lines.append(
            f"| {row['seed']} | {_pct(row['match_accuracy'])} | {_pct(row['finding_accuracy'])} | "
            f"{_pct(row['auto_rate'])} | {row['valid_filed']} | {row['evidence_gaps']} | "
            f"{'yes' if row['passed'] else 'no'} | {row['generate_s']} | {row['eval_s']} |"
        )
    rows = report["seeds"]
    if rows:
        lines += [
            "",
            f"Average: match {_pct(sum(r['match_accuracy'] for r in rows) / len(rows))}, "
            f"finding {_pct(sum(r['finding_accuracy'] for r in rows) / len(rows))}, "
            f"filed automatically {_pct(sum(r['auto_rate'] for r in rows) / len(rows))}; "
            f"passed {sum(1 for r in rows if r['passed'])} of {len(rows)}.",
        ]
    bare = report["no_key"]
    lines += [
        "",
        "## Without `_key/` (how the judges run it)",
        "",
        f"Seed {bare['seed']} with `_key/` deleted: results.json written: {'yes' if bare['results_written'] else 'no'}; "
        f"complete: {bare['complete']}; {bare['records']} deduction records; "
        f"errors: {len(bare['errors'])}; scoring skipped: {'yes' if not bare['scored'] else 'no'}.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=list(FRESH))
    args = parser.parse_args()
    report = run(tuple(args.seeds))
    print((HERE / "seeds.md").read_text(encoding="utf-8"))
    if not all(row.get("passed") for row in report["seeds"]):
        sys.exit(1)


if __name__ == "__main__":
    main()
