"""The hand-labelled cases in research/testset/cases.jsonl, run against the real code.

Each case was written by hand with its expected answer and why it is hard. They
are not taken from any answer key, and no rule was tuned to them.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from shelfguard.agreements import parse_terms, read_agreements
from shelfguard.matching import match_one
from shelfguard.models import Deduction, Visit
from shelfguard.notes import mechanic_shown, visit_out_of_stock

CASES = [
    json.loads(line)
    for line in (
        Path(__file__).resolve().parents[1] / "research" / "testset" / "cases.jsonl"
    )
    .read_text(encoding="utf-8")
    .splitlines()
    if line.strip()
]


def _deal(agreement_id: str, retailer: str, code: str, stores: str) -> dict[str, str]:
    return {
        "id": agreement_id,
        "text": (
            f"# Trade promotion agreement {agreement_id}\n\n"
            f"Retailer: Test Mart ({retailer}).\nPromo code: {code}.\nStores: {stores}.\n"
            "Mechanic: price cut on the listed products.\nCompliance threshold: 70%.\n"
            "Monthly fee: Rs. 50000.\nValid for November 2025 through January 2026.\n"
        ),
    }


DEALS = read_agreements(
    [
        _deal("A002", "R001", "NV-R001-25-0966", "S0007, S0008"),
        _deal("A009", "R001", "NV-R001-25-1111", "S0020"),
        _deal("A050", "R002", "NV-R002-25-4410", "S0100"),
    ],
    [],
).views


def _id(case: dict[str, Any]) -> str:
    return f"{case['kind']}: {case['why']}"


@pytest.mark.parametrize(
    "case", [c for c in CASES if c["kind"] == "reference"], ids=_id
)
def test_reference(case: dict[str, Any]) -> None:
    line = Deduction(
        deduction_id="D0001",
        retailer_id=case["retailer"],
        invoice_id="INV-1",
        day=date(2025, 12, 5),
        period_start=date(2025, 11, 1),
        period_end=date(2025, 11, 30),
        amount=50_000,
        stores_cited=tuple(case.get("stores") or ["S0007"]),
        reference_text=case["input"],
    )
    # Order does not matter: the scorer compares the set of agreements.
    assert sorted(match_one(line, DEALS)) == sorted(case["expected"])


@pytest.mark.parametrize("case", [c for c in CASES if c["kind"] == "term"], ids=_id)
def test_term(case: dict[str, Any]) -> None:
    terms, _ = parse_terms(case["input"])
    assert terms.get(case["term"]) == case["expected"]


@pytest.mark.parametrize("case", [c for c in CASES if c["kind"] == "visit"], ids=_id)
def test_visit(case: dict[str, Any]) -> None:
    given = case["input"]
    visit = Visit(
        visit_id="V1",
        store_id="S0007",
        day=date(2025, 11, 3),
        display_present=given.get("display_present"),
        shelf_share_pct=None,
        promo_price_seen=given.get("promo_price_seen"),
        out_of_stock=False,
        rep_notes=given["notes"],
    )
    shown = mechanic_shown(
        given["mechanic"],
        visit.display_present,
        None,
        visit.promo_price_seen,
        None,
        visit.rep_notes,
    )
    assert {"shown": shown, "out_of_stock": visit_out_of_stock(visit)} == case[
        "expected"
    ]


def test_the_set_is_small_and_explains_itself() -> None:
    assert 20 <= len(CASES) <= 200
    assert all(case.get("why") for case in CASES)
