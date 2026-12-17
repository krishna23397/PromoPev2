"""One demo folder with every kind of data: normal, clumsy, and faulty.

    python -m uv run python data/real_business.py            -> data/real_business

It starts from a finished data folder (data/out), then

1. clumsy (data/clumsy.py): a share of deduction references garbled the way people
   and scanners write them, and rep notes rewritten in mixed English and Tamil. The
   rest stays as written, so the rules still answer most lines, fuzzy reads the
   garbled ones, and the unsure ones wait for the model with approval;
2. review faults: four data errors a person must fix, each behind real deductions
   (Review data, the data-quality gate, Fix it here):
   - a deal missing its monthly fee         (held whatever the gate says)
   - a deal whose term ends before it starts
   - a store visit with shelf share 150%
   - a store visit entered twice

The planted data's own quality faults (data/out's 32) stay too. No answer key is
copied: a demo folder is run, not scored. What was planted is written to
data/real_business_planted.json next to the folder.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from clumsy import _settings, make_clumsy  # noqa: E402

from shelfguard.agreements import load_agreements  # noqa: E402
from shelfguard.csvdata import load_deductions, read_rows  # noqa: E402
from shelfguard.match_router import route_all  # noqa: E402
from shelfguard.matching import match_all  # noqa: E402

# a deal's term and fee, written as a table row, a numbered line or a plain line
_TERM = re.compile(r"^(.*\b(?:Term|Validity)\b\W*?)(\w.*?) – (.+?)(\s*\|?\.?)$", re.M)
_FEE_ROW = re.compile(
    r"^.*\b(?:monthly (?:promotion )?fee|monthly consideration)\b.*\n", re.M | re.I
)


def _shown(path: Path) -> str:
    """A path inside the project as written from its root; any other as given."""

    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def plant_faults(out: Path, src: Path) -> list[dict[str, Any]]:
    """Plant the four review faults in deals and visits that real deductions rest on.

    Only deals whose every line still names the deal's code on the clumsy text are used,
    so each fault shows in Review data without a model call.
    """

    views = load_agreements(out / "agreements", read_rows(out / "stores.csv"))
    by_id = {view.agreement_id: view for view in views}
    deductions = load_deductions(src / "deductions.csv")
    # what the run will answer without the model, line by line, on the clumsy text
    # and only where the text names the deal's code: a broken deal no longer fits a
    # line by its stores and month, so a line found that way would lose its deal
    routes = route_all(load_deductions(out / "deductions.csv"), views)
    answers = {
        route.deduction_id: route.answer
        for route in routes
        if not route.needs_model and not route.reason.startswith("it names nothing")
    }
    # a deal whose dates are reversed stays linked only where the code is printed whole
    printed = {
        r.deduction_id for r in routes if r.reason.startswith("the code is printed")
    }
    by_line = {d.deduction_id: d for d in deductions}
    lines: dict[str, list[Any]] = defaultdict(list)
    for deduction_id, ids in match_all(deductions, views).items():
        for agreement_id in ids:
            lines[agreement_id].append(by_line[deduction_id])
    used = {
        agreement_id: items
        for agreement_id, items in lines.items()
        if all(answers.get(item.deduction_id) == [agreement_id] for item in items)
    }
    files = {path.stem: path for path in (out / "agreements").glob("*.md")}
    amended = {stem.split("_")[0] for stem in files if "_amend_" in stem}

    def table_deal(skip: set[str], *, whole_code: bool = False) -> str:
        # the deal with the most lines first, so the fault holds more of the run
        for agreement_id in sorted(used, key=lambda a: (-len(used[a]), a)):
            if (
                agreement_id in skip
                or agreement_id in amended
                or agreement_id not in files
            ):
                continue
            if whole_code and any(
                d.deduction_id not in printed for d in used[agreement_id]
            ):
                continue
            text = files[agreement_id].read_text(encoding="utf-8")
            if _FEE_ROW.search(text) and _TERM.search(text):
                return agreement_id
        raise SystemExit("no agreement with a fee and a term line to plant a fault in")

    planted: list[dict[str, Any]] = []
    fee_deal = table_deal(set())
    path = files[fee_deal]
    path.write_text(
        _FEE_ROW.sub("", path.read_text(encoding="utf-8"), count=1), encoding="utf-8"
    )
    planted.append(
        {
            "fault": "deal missing its monthly fee",
            "where": f"agreements/{fee_deal}.md",
            "kind": "agreement_missing_fields",
            "deal": fee_deal,
            "lines": sorted(d.deduction_id for d in used[fee_deal]),
        }
    )

    date_deal = table_deal({fee_deal}, whole_code=True)
    path = files[date_deal]
    text = path.read_text(encoding="utf-8")
    term = _TERM.search(text)
    assert term is not None
    path.write_text(
        text.replace(
            term.group(0),
            f"{term.group(1)}{term.group(3)} – {term.group(2)}{term.group(4)}",
        ),
        encoding="utf-8",
    )
    planted.append(
        {
            "fault": "deal term ends before it starts",
            "where": f"agreements/{date_deal}.md",
            "kind": "agreement_dates_reversed",
            "deal": date_deal,
            "was": f"{term.group(2)} – {term.group(3)}",
            "lines": sorted(d.deduction_id for d in used[date_deal]),
        }
    )

    with (out / "visits.csv").open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields = list(reader.fieldnames or [])
        visits = list(reader)
    taken = {fee_deal, date_deal}

    def visit_for(skip: set[str]) -> tuple[str, Any, dict[str, str]]:
        for agreement_id in sorted(used):
            if agreement_id in skip or agreement_id not in by_id:
                continue
            for deduction in used[agreement_id]:
                for visit in visits:
                    if (
                        visit["store_id"] in by_id[agreement_id].stores
                        and visit["date"][:7] == deduction.month
                    ):
                        return agreement_id, deduction, visit
        raise SystemExit("no visit to plant a fault in")

    deal, deduction, visit = visit_for(taken)
    was = visit["shelf_share_pct"]
    visit["shelf_share_pct"] = "150"
    planted.append(
        {
            "fault": "store visit with shelf share 150%",
            "where": f"visits.csv, visit {visit['visit_id']}",
            "kind": "visit_bad_value",
            "deal": deal,
            "store": visit["store_id"],
            "month": deduction.month,
            "was": was,
            "lines": [deduction.deduction_id],
        }
    )
    taken.add(deal)

    deal, deduction, visit = visit_for(taken)
    visits.insert(visits.index(visit) + 1, dict(visit))
    planted.append(
        {
            "fault": "store visit entered twice",
            "where": f"visits.csv, visit {visit['visit_id']}",
            "kind": "visit_duplicate_id",
            "deal": deal,
            "store": visit["store_id"],
            "month": deduction.month,
            "lines": [deduction.deduction_id],
        }
    )
    with (out / "visits.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(visits)
    return planted


def build(src: Path, out: Path, seed: int | None = None) -> dict[str, Any]:
    if not (src / "deductions.csv").exists():
        raise SystemExit(f"{src} has no deductions.csv: run make data first")
    if out.resolve() == src.resolve():
        raise SystemExit("--out must be a new folder, not the source")
    settings = _settings(HERE / "generator.yaml")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "clumsy"
        summary = make_clumsy(
            src,
            work,
            deductions=float(settings["deductions"]),
            notes=float(settings["notes"]),
            seed=int(settings["seed"]) if seed is None else seed,
        )
        if out.exists():
            shutil.rmtree(out)
        # A demo folder carries no answer key: it is run, not scored.
        shutil.copytree(work, out, ignore=shutil.ignore_patterns("_key"))
    planted = plant_faults(out, src)
    report = {
        "folder": _shown(out),
        "from": _shown(src),
        "clumsy": {
            "references_garbled": summary["references_garbled"],
            "notes_rewritten": summary["notes_rewritten"],
            "styles": summary["reference_styles"],
        },
        "review_faults": planted,
    }
    (out.parent / f"{out.name}_planted.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--src", type=Path, default=ROOT / "data" / "out")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "real_business")
    parser.add_argument(
        "--seed", type=int, help="clumsy seed (generator.yaml by default)"
    )
    args = parser.parse_args(argv)
    report = build(args.src, args.out, args.seed)
    clumsy = report["clumsy"]
    print(
        f"{args.out.as_posix()}: {clumsy['references_garbled']} references garbled, "
        f"{clumsy['notes_rewritten']} notes rewritten"
    )
    for fault in report["review_faults"]:
        print(f"  {fault['fault']}: {fault['where']} -> {', '.join(fault['lines'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
