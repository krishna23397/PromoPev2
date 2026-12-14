"""Store visits against the till (shelfguard/visits.py): read-only checks for people.

Pinned on seed 42: the planted rep notes that contradict a ticked box, the shop S025
whose notes say full price while the till sold at a discount, visits marked out of
stock while the deal's products sold, and the planted bad sales rows.
"""

from __future__ import annotations

import csv
import shutil
from pathlib import Path
from typing import Any

import pytest

from data.generate import generate
from shelfguard.agreements import load_agreements
from shelfguard.visits import review_visits

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("visits_data")
    generate(seed=42, out=out)
    return out


@pytest.fixture(scope="module")
def review(data: Path) -> dict[str, Any]:
    return review_visits(data, ROOT)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _count(review: dict[str, Any], kind: str) -> int:
    return int(next(c["count"] for c in review["checks"] if c["kind"] == kind))


def _visit(review: dict[str, Any], visit_id: str) -> dict[str, Any]:
    return next(v for v in review["visits"] if v["visit_id"] == visit_id)


def test_a_note_against_the_box_is_shown(review: dict[str, Any]) -> None:
    assert _count(review, "visit_notes_contradict") == 16
    v412 = _visit(review, "V000412")
    kinds = {p["kind"] for p in v412["problems"]}
    assert "visit_notes_contradict" in kinds
    assert v412["agreement_id"] == "A009" and v412["mechanic"] == "price_cut"


def test_the_till_contradicts_a_full_price_note(review: dict[str, Any]) -> None:
    v412 = _visit(review, "V000412")
    assert "price_missed_discounted" in {p["kind"] for p in v412["problems"]}
    # Each sales line is cited by the table's key columns and quotes price vs list.
    first = v412["evidence"][0]
    assert first["source"] == "sales_weekly"
    week, store, product = first["id"].split("|")
    assert store == "S025" and week.startswith("2026-01") and product.startswith("P")
    assert "list" in first["quote"]


def test_out_of_stock_with_normal_sales_is_flagged(review: dict[str, Any]) -> None:
    flagged = [
        v
        for v in review["visits"]
        if any(p["kind"] == "oos_but_selling" for p in v["problems"])
    ]
    assert flagged and all(v["out_of_stock"] == "true" for v in flagged)
    assert all(e["source"] == "sales_weekly" for v in flagged for e in v["evidence"])


def test_unknown_shops_and_bad_sales_rows_surface(review: dict[str, Any]) -> None:
    assert _count(review, "visit_unknown_store") == 4
    assert review["totals"]["zero_sales_weeks"] == 3
    assert all(row["units"] <= 0 for row in review["stock"])


def test_a_till_at_full_price_is_caught(data: Path, tmp_path: Path) -> None:
    """Put one price-cut shop-month at list price: a visit that saw the promo is flagged."""

    copy = tmp_path / "data"
    shutil.copytree(data, copy)
    visits = _read(copy / "visits.csv")
    stores = _read(copy / "stores.csv")
    deals = [
        d
        for d in load_agreements(copy / "agreements", stores)
        if d.mechanic == "price_cut"
    ]
    deal = deals[0]
    visit = next(
        v
        for v in visits
        if v["store_id"] in deal.stores
        and deal.start.isoformat() <= v["date"] <= deal.end.isoformat()
        and v["promo_price_seen"] == "true"
        and "regular price" not in v["rep_notes"]
    )
    month = visit["date"][:7]
    prices = {p["product_id"]: p["list_price"] for p in _read(copy / "products.csv")}
    sales_path = copy / "sales_weekly.csv"
    sales = _read(sales_path)
    for row in sales:
        if (
            row["store_id"] == visit["store_id"]
            and row["product_id"] in deal.products
            and row["week"][:7] == month
        ):
            row["price"] = prices[row["product_id"]]
    with open(sales_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(sales[0]))
        writer.writeheader()
        writer.writerows(sales)

    after = review_visits(copy, ROOT)
    hit = next(v for v in after["visits"] if v["visit_id"] == visit["visit_id"])
    assert "price_seen_full_price" in {p["kind"] for p in hit["problems"]}
    assert all("list" in e["quote"] for e in hit["evidence"])
