"""Fixing data from the app: one cell, one copied row, or a deal's terms, each kept and logged."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from shelfguard import datafix
from shelfguard.agreements import parse_terms

HEADER = "visit_id,store_id,date,display_present,shelf_share_pct,promo_price_seen,out_of_stock,rep_notes\n"


def _folder(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    (data / "agreements").mkdir(parents=True)
    (data / "_key").mkdir()
    (data / "_key" / "answers.json").write_text("{}", encoding="utf-8")
    (data / "visits.csv").write_text(
        HEADER
        + "V00001,S0019,2025-11-01,false,52.9,false,false,ok\n"
        + "V00001,S0019,2025-11-01,false,52.9,false,false,ok\n"
        + "V00044,S0008,2025-11-05,true,150,true,false,ellam correct\n",
        encoding="utf-8",
    )
    (data / "stores.csv").write_text(
        "store_id,retailer_id\nS0008,R001\nS0019,R001\n", encoding="utf-8"
    )
    (data / "agreements" / "A001.md").write_text(
        "# Agreement A001\n\n| Term | Detail |\n|---|---|\n"
        "| Term | 1st Nov 2025 – 30th Apr 2026 |\n| Promotion code | NV-R001-25-8902 |\n",
        encoding="utf-8",
    )
    return data


def test_set_cell_changes_one_value_and_keeps_the_old_file(tmp_path: Path) -> None:
    data = _folder(tmp_path)
    out = datafix.set_cell(
        data, "visits.csv", 4, "V00044", "shelf_share_pct", "150", "59.8", "a@b.co"
    )
    assert out["ok"] and "150" in out["message"]
    lines = (data / "visits.csv").read_text(encoding="utf-8").splitlines()
    assert lines[3] == "V00044,S0008,2025-11-05,true,59.8,true,false,ellam correct"
    assert lines[1] == lines[2]  # nothing else moved
    log = datafix.history(data)
    assert (
        log[0]["old"] == "150" and log[0]["new"] == "59.8" and log[0]["by"] == "a@b.co"
    )
    assert "150" in (data / datafix.FIXES / log[0]["backup"]).read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize(
    ("column", "value", "words"),
    [
        ("shelf_share_pct", "120", "0 to 100"),
        ("shelf_share_pct", "lots", "number"),
        ("display_present", "maybe", "true, false"),
        ("date", "5/11/2025", "YYYY-MM-DD"),
        ("store_id", "S9999", "not in stores.csv"),
        ("rep_notes", "x", "cannot be changed"),
    ],
)
def test_set_cell_refuses_a_value_the_scan_would_flag(
    tmp_path: Path, column: str, value: str, words: str
) -> None:
    data = _folder(tmp_path)
    rows = (data / "visits.csv").read_text(encoding="utf-8").splitlines()
    header = rows[0].split(",")
    old = rows[3].split(",")[header.index(column)]
    with pytest.raises(datafix.FixError, match=words):
        datafix.set_cell(data, "visits.csv", 4, "V00044", column, old, value)
    assert not (data / datafix.FIXES).exists()


def test_set_cell_refuses_when_the_file_changed_since_the_page_read_it(
    tmp_path: Path,
) -> None:
    data = _folder(tmp_path)
    with pytest.raises(datafix.FixError, match="no longer"):
        datafix.set_cell(
            data, "visits.csv", 3, "V00044", "shelf_share_pct", "150", "59.8"
        )
    with pytest.raises(datafix.FixError, match="now"):
        datafix.set_cell(
            data, "visits.csv", 4, "V00044", "shelf_share_pct", "99", "59.8"
        )


def test_only_the_run_files_can_be_changed(tmp_path: Path) -> None:
    data = _folder(tmp_path)
    for file in (
        "_key/answers.json",
        "../outside.csv",
        "stores.csv",
        "agreements/../visits.csv",
    ):
        with pytest.raises(datafix.FixError):
            datafix.set_cell(data, file, 2, "x", "shelf_share_pct", "", "1")


def test_delete_copy_removes_only_a_real_copy(tmp_path: Path) -> None:
    data = _folder(tmp_path)
    with pytest.raises(datafix.FixError, match="only once"):
        datafix.delete_copy(data, "visits.csv", 4, "V00044")
    datafix.delete_copy(data, "visits.csv", 3, "V00001")
    lines = (data / "visits.csv").read_text(encoding="utf-8").splitlines()
    assert [line.split(",")[0] for line in lines[1:]] == ["V00001", "V00044"]


def test_correct_terms_adds_a_table_the_parser_reads(tmp_path: Path) -> None:
    data = _folder(tmp_path)
    before = (data / "agreements" / "A001.md").read_text(encoding="utf-8")
    datafix.correct_terms(data, "agreements/A001.md", {"monthly_fee_inr": "81000"})
    datafix.correct_terms(
        data,
        "agreements/A001.md",
        {
            "start_date": "2025-11-01",
            "end_date": "2025-12-31",
            "compliance_threshold_pct": "70",
        },
    )
    text = (data / "agreements" / "A001.md").read_text(encoding="utf-8")
    assert text.startswith(before.rstrip())  # the signed text stays
    assert text.count(datafix._HEADING) == 1
    terms, _ = parse_terms(text)
    assert terms["monthly_fee_inr"] == "81000"
    assert (terms["start_date"], terms["end_date"]) == ("2025-11-01", "2025-12-31")
    assert terms["compliance_threshold_pct"] == "70"
    assert len(datafix.history(data)) == 2


def test_correct_terms_refuses_a_term_that_ends_before_it_starts(
    tmp_path: Path,
) -> None:
    data = _folder(tmp_path)
    with pytest.raises(datafix.FixError, match="end after"):
        datafix.correct_terms(
            data,
            "agreements/A001.md",
            {"start_date": "2025-12-01", "end_date": "2025-11-30"},
        )


def test_review_test_folder_is_fixed_by_the_same_calls(tmp_path: Path) -> None:
    source = Path(__file__).resolve().parents[1] / "data" / "review_test"
    if not (source / "visits.csv").exists():
        pytest.skip("data/review_test is not set up")
    data = tmp_path / "review_test"
    shutil.copytree(source, data, ignore=shutil.ignore_patterns("_key", ".fixes"))
    from shelfguard.quality import scan

    before = {(i["kind"], i["file"]) for i in scan(data) if i["severity"] == "error"}
    assert ("visit_bad_value", "visits.csv") in before
    datafix.set_cell(data, "visits.csv", 46, "V00044", "shelf_share_pct", "150", "59.8")
    datafix.delete_copy(data, "visits.csv", 3, "V00001")
    datafix.correct_terms(data, "agreements/A001.md", {"monthly_fee_inr": "81000"})
    datafix.correct_terms(
        data,
        "agreements/A023.md",
        {"start_date": "2025-11-01", "end_date": "2025-12-31"},
    )
    after = [i for i in scan(data) if i["severity"] == "error"]
    assert after == []
