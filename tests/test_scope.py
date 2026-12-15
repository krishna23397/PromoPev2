"""The master filter: checked input, the index by retailer and month, and a run on a slice
that decides its lines exactly as a run on the whole data does."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from shelfguard.scope import (
    EVERYTHING,
    Buckets,
    from_payload,
    from_query,
    make_scope,
    merge_results,
    month_of,
    slice_folder,
)
from usecase.run import ROOT, run_usecase


def test_a_scope_is_checked() -> None:
    assert make_scope("R01, R02", "2026-01", "2026-03").retailers == {"R01", "R02"}
    assert from_query({}) == EVERYTHING
    assert from_payload(None) == EVERYTHING
    with pytest.raises(ValueError, match="YYYY-MM"):
        make_scope([], "2026-13", "")
    with pytest.raises(ValueError, match="after the last"):
        make_scope([], "2026-05", "2026-01")
    with pytest.raises(ValueError, match="retailer id"):
        make_scope(["R01; DROP TABLE"], "", "")


def test_months_and_spans() -> None:
    scope = make_scope(["R01"], "2026-02", "2026-04")
    assert month_of("2026-03-01") == "2026-03"
    assert month_of(date(2026, 3, 9)) == "2026-03"
    assert scope.contains("R01", "2026-04") and not scope.contains("R01", "2026-05")
    assert not scope.contains("R02", "2026-03")
    # An agreement running Jan to Jun overlaps Feb to Apr; one ending in Jan does not
    assert scope.overlaps("2026-01-01", "2026-06-30")
    assert not scope.overlaps("2025-07-01", "2026-01-31")
    assert make_scope([], "2026-07", "").has_month("2026-12")
    assert scope.describe({"R01": "MoreMart"}) == "MoreMart (R01), 2026-02 to 2026-04"


def test_buckets_select_keeps_order() -> None:
    rows = [
        {"id": i, "r": r, "m": m}
        for i, (r, m) in enumerate(
            [("R1", "2026-01"), ("R2", "2026-01"), ("R1", "2026-02"), ("R1", "2026-03")]
        )
    ]
    index = Buckets(rows, lambda x: str(x["r"]), lambda x: str(x["m"]))
    assert index.select(EVERYTHING) is rows
    picked = index.select(make_scope(["R1"], "2026-02", ""))
    assert [x["id"] for x in picked] == [2, 3]
    assert index.select(make_scope(["R9"], "", "")) == []
    per, months = index.facets()
    assert per == {"R1": 3, "R2": 1} and months == ["2026-01", "2026-02", "2026-03"]


@pytest.fixture(scope="module")
def shelf_data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from data.generate import generate

    out = tmp_path_factory.mktemp("shelf")
    generate(11, out)
    return out


def _run(data_dir: Path, out: Path) -> dict[str, dict[str, Any]]:
    result = run_usecase(
        ROOT / "usecase" / "usecase.yaml",
        data_dir=data_dir,
        dry_run=True,
        unattended=True,
        results_out=out,
        overrides={"proof": {"method": "rules"}},
    )
    assert result.record.status != "failed", result.record.error
    rows = json.loads(out.read_text(encoding="utf-8"))["records"]["deductions"]
    return {row["deduction_id"]: row for row in rows}


def test_a_run_on_a_slice_decides_as_the_whole_run(
    shelf_data: Path, tmp_path: Path
) -> None:
    scope = make_scope(["R01", "R03"], "2026-02", "2026-05")
    whole = _run(shelf_data, tmp_path / "whole.json")
    sliced_dir = tmp_path / "slice"
    counts = slice_folder(shelf_data, sliced_dir, scope)
    assert not (sliced_dir / "_key").exists()
    part = _run(sliced_dir, tmp_path / "part.json")
    assert counts["deductions.csv"] == len(part) > 0
    keys = ("agreement_ids", "finding", "reason", "disputable_amount", "route")
    for deduction_id, row in part.items():
        assert {k: row[k] for k in keys} == {k: whole[deduction_id][k] for k in keys}

    merged = tmp_path / "merged.json"
    summary = merge_results(
        tmp_path / "whole.json", tmp_path / "part.json", merged, set(part)
    )
    assert summary == {
        "rerun": len(part),
        "kept": len(whole) - len(part),
        "total": len(whole),
    }
    rows = json.loads(merged.read_text(encoding="utf-8"))["records"]["deductions"]
    assert [r["deduction_id"] for r in rows] == sorted(whole)
