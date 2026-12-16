"""Raw silo exports -> the standard folder: values, field mapping, daily to weekly."""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path

from contract.model import FakeModel
from shelfguard.ingest import (
    ingest,
    map_fields,
    parse_any_date,
    parse_any_money,
    parse_bool,
    parse_list,
    parse_number,
    parse_period,
)


def write(path: Path, header: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_money_is_an_int_or_a_float_never_text() -> None:
    assert parse_any_money("Rs 64,104.00") == 64104
    assert isinstance(parse_any_money("Rs 64,104.00"), int)
    assert parse_any_money("₹1,23,456.50") == 123456.5
    assert parse_any_money("INR 93,000") == 93000
    assert parse_any_money("1.2 lakh") == 120000
    assert parse_any_money("12.345") == 12.35  # paise kept to two places
    assert parse_any_money("about a lot") is None


def test_dates_periods_flags_lists_and_numbers() -> None:
    assert parse_any_date("05/12/2025") == date(2025, 12, 5)
    assert parse_any_date("05/12/2025", "MDY") == date(2025, 5, 12)
    assert parse_any_date("01-Nov-2025 10:32") == date(2025, 11, 1)
    assert parse_any_date("2025-11-01") == date(2025, 11, 1)
    assert parse_period("Nov-2025") == (date(2025, 11, 1), date(2025, 11, 30))
    assert parse_period("Feb'26") == (date(2026, 2, 1), date(2026, 2, 28))
    assert parse_period("01/11/2025 - 15/11/2025") == (
        date(2025, 11, 1),
        date(2025, 11, 15),
    )
    assert [parse_bool(v) for v in ("Yes", "N", "OOS", "Available", "maybe")] == [
        True,
        False,
        True,
        False,
        None,
    ]
    assert parse_list("S0005, s0036; S0058") == "S0005|S0036|S0058"
    assert parse_number("52.9%") == 52.9
    assert parse_number("₹60.00") == 60


def test_a_close_column_name_maps_when_its_values_fit() -> None:
    headers = ["Outlt Cd", "Visit Number", "Dt of Visit", "Disp Put Up", "Junk"]
    samples = {
        "Outlt Cd": ["S0001", "S0002"],
        "Visit Number": ["V1", "V2"],
        "Dt of Visit": ["01/11/2025", "02/11/2025"],
        "Disp Put Up": ["Yes", "No"],
        "Junk": ["hello", "world"],
    }
    found = {
        m.target: (m.source, m.method)
        for m in map_fields("visits.csv", headers, samples)
    }
    assert found["visit_id"] == ("Visit Number", "synonym")
    assert found["store_id"][0] == "Outlt Cd"
    assert found["store_id"][1] == "similar"
    assert found["date"][0] == "Dt of Visit"
    assert found["display_present"][0] == "Disp Put Up"
    assert "Junk" not in {source for source, _ in found.values()}


def _silos(raw: Path) -> None:
    write(
        raw / "erp" / "customers.csv",
        ["Cust Code", "Customer Name"],
        [["R01", "Shop One"]],
    )
    write(
        raw / "erp" / "outlets.csv",
        ["Outlet Code", "Cust Code", "Zone", "Beat Cluster"],
        [["S001", "R01", "North", "R01-N"], ["S002", "R01", "North", "R01-N"]],
    )
    write(
        raw / "finance" / "claims.csv",
        [
            "Claim No",
            "Customer Code",
            "Debit Note No",
            "Claim Date",
            "Claim Period",
            "Claim Amount",
            "Outlets",
            "Narration",
        ],
        [
            [
                "D001",
                "R01",
                "INV1",
                "05/12/2025",
                "Nov-2025",
                "Rs 64,104.50",
                "S001, S002",
                "A001 Nov",
            ]
        ],
    )
    write(
        raw / "field" / "visits.csv",
        [
            "Visit Ref",
            "Outlet",
            "Visited On",
            "Display Put Up?",
            "Shelf Share",
            "Promo Price Seen",
            "Stock Status",
            "Remarks",
        ],
        [
            ["V1", "S001", "03-Nov-2025 10:00", "Yes", "40%", "Y", "Available", "ok"],
            ["V2", "S002", "04-Nov-2025 11:00", "", "", "N", "OOS", ""],
        ],
    )
    # Two days of one Monday week (3 Nov 2025) for one product: 10 at 5.00, 30 at 6.00
    write(
        raw / "dms" / "daily.csv",
        ["Bill Date", "Outlet Code", "SKU Code", "Qty", "Rate"],
        [
            ["03/11/2025", "S001", "P01", "10", "5.00"],
            ["05/11/2025", "S001", "P01", "30", "6.00"],
        ],
    )
    write(raw / "notes.csv", ["Whatever", "Else"], [["a", "b"]])


def test_ingest_writes_the_standard_folder_and_its_report(tmp_path: Path) -> None:
    raw, out = tmp_path / "raw", tmp_path / "std"
    _silos(raw)
    report = ingest(raw, out)

    claim = read(out / "deductions.csv")[0]
    assert claim["amount"] == "64104.5"
    assert (claim["period_start"], claim["period_end"]) == ("2025-11-01", "2025-11-30")
    assert claim["stores_cited"] == "S001|S002"
    assert claim["date"] == "2025-12-05"

    visits = {row["visit_id"]: row for row in read(out / "visits.csv")}
    assert visits["V1"]["display_present"] == "true"
    assert visits["V1"]["shelf_share_pct"] == "40"
    assert visits["V2"]["out_of_stock"] == "true"
    assert visits["V2"]["display_present"] == ""  # unknown stays unknown

    week = read(out / "sales_weekly.csv")
    assert week == [
        {
            "week": "2025-11-03",
            "store_id": "S001",
            "product_id": "P01",
            "units": "40",
            "price": "5.75",
        }
    ]
    daily = next(f for f in report["files"] if f["file"] == "dms/daily.csv")
    assert daily["grain"] == "daily"
    assert report["unrecognised"] == ["notes.csv"]
    assert "products.csv" in report["missing_tables"]
    assert json.loads((out / "standardize_report.json").read_text("utf-8"))["files"]


def test_the_model_maps_a_field_only_when_given_and_its_answer_is_checked(
    tmp_path: Path,
) -> None:
    raw = tmp_path / "raw"
    write(
        raw / "outlets.csv",
        ["Outlet Code", "Cust Code", "Zone", "Col7"],
        [["S001", "R01", "North", "R01-N"], ["S002", "R01", "South", "R01-S"]],
    )
    free = ingest(raw, tmp_path / "free")
    stores = next(f for f in free["files"] if f["table"] == "stores.csv")
    assert "cluster" in stores["missing"]
    assert free["model"]["calls"] == 0

    model = FakeModel(
        ['{"mappings": [{"target": "cluster", "source": "Col7", "confidence": 0.8}]}']
    )
    paid = ingest(raw, tmp_path / "paid", model=model)
    stores = next(f for f in paid["files"] if f["table"] == "stores.csv")
    assert "cluster" not in stores["missing"]
    assert any(
        m["method"] == "model" and m["source"] == "Col7" for m in stores["mapping"]
    )
    assert paid["model"]["calls"] == 1
    assert read(tmp_path / "paid" / "stores.csv")[0]["cluster"] == "R01-N"
