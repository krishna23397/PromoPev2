"""Improved fuzzy reading, the agentic router, and clumsy mode."""

import csv
import json
import random
from datetime import date
from pathlib import Path

from data.clumsy import clumsy_note, clumsy_reference, make_clumsy
from shelfguard.fuzzy import code_similarity, fuzzy_match
from shelfguard.match_router import assess, estimate, route_all, summary
from shelfguard.matching import match_one
from shelfguard.models import AgreementView, Deduction


def agreement(
    agreement_id: str = "A014",
    promo: str = "PC-1014",
    stores: tuple[str, ...] = ("S001", "S002"),
) -> AgreementView:
    return AgreementView(
        agreement_id=agreement_id,
        retailer_id="R01",
        promo_code=promo,
        mechanic="display",
        start=date(2026, 1, 1),
        end=date(2026, 6, 30),
        fee=100_000,
        threshold_pct=80,
        shelf_share=None,
        stores=frozenset(stores),
    )


def deduction(
    text: str, stores: tuple[str, ...] = ("S001", "S002"), deduction_id: str = "D001"
) -> Deduction:
    return Deduction(
        deduction_id=deduction_id,
        retailer_id="R01",
        invoice_id="INV1",
        day=date(2026, 3, 8),
        period_start=date(2026, 3, 1),
        period_end=date(2026, 3, 31),
        amount=100_000,
        stores_cited=tuple(stores),
        reference_text=text,
    )


DEALS = [
    agreement("A014", "PC-1014", ("S001", "S002")),
    agreement("A022", "PC-1022", ("S003",)),
]


def test_code_similarity_forgives_lookalike_letters_not_other_digits() -> None:
    assert code_similarity("A014", "A014") == 1.0
    assert 0.8 <= code_similarity("AO14", "A014") < 1.0  # O read for 0
    assert code_similarity("A015", "A014") == 0.0  # another digit is another deal
    assert code_similarity("A14", "A014") == 0.9  # zero padding only
    assert code_similarity("B014", "A014") == 0.0  # another letter prefix
    assert code_similarity("2014", "A014") == 0.0  # a year is not a code


def test_fuzzy_reads_a_scanned_code_the_rule_cannot() -> None:
    row = deduction("Promo fee AOl4 for March", stores=("S999",))
    assert match_one(row, DEALS, method="normalized") == []
    found = fuzzy_match(row, row.reference_text or "", DEALS)
    assert found.agreement_ids == ["A014"]
    assert found.confidence >= 0.8


def test_fuzzy_reads_an_agreement_number_and_a_spelled_one() -> None:
    for text in ("agrmt no. 14 claim", "deal fourteen claim"):
        row = deduction(text, stores=("S999",))
        assert fuzzy_match(row, text, DEALS).agreement_ids == ["A014"], text


def test_a_month_and_an_invoice_do_not_name_a_deal() -> None:
    for text in (
        "Deducted on INV-R003-315972 for 11/2025",
        "NutriVale TPR 2026-03",
    ):
        found = fuzzy_match(deduction(text), text, DEALS)
        assert not found.names_something, text


def test_router_trusts_a_clean_code_and_answers_with_rules() -> None:
    route = assess(deduction("Display fee PC-1014 March"), DEALS)
    assert route.confidence == 1.0
    assert route.answered_by == "rules"
    assert route.answer == ["A014"]
    assert not route.needs_model


def test_router_uses_fuzzy_free_when_it_is_sure_and_the_deal_fits() -> None:
    route = assess(deduction("Promo fee AOl4 for March"), DEALS)
    assert route.answered_by == "fuzzy"
    assert route.answer == ["A014"]
    assert not route.needs_model


def test_router_sends_an_unreadable_fragment_to_the_model() -> None:
    route = assess(deduction("5184 / NV R007 25 claim"), DEALS)
    assert route.needs_model
    assert route.answered_by == "model"
    assert route.confidence < 0.3


def test_estimate_prices_only_the_lines_that_need_the_model() -> None:
    rows = [
        deduction("Display fee PC-1014 March", deduction_id="D001"),
        deduction("5184 / NV R007 25 claim", deduction_id="D002"),
    ]
    routes = route_all(rows, DEALS)
    assert summary(routes)["needs_model"] == 1
    plan = estimate(routes, rows, DEALS, price_in_per_mtok=1.0, price_out_per_mtok=5.0)
    assert plan.lines == 1 and plan.calls == 1
    assert plan.cost_usd is not None and plan.cost_usd > 0
    assert estimate(routes, rows, DEALS).cost_usd is None  # no price, no guess


def test_clumsy_reference_keeps_the_deal_and_notes_keep_negation() -> None:
    rng = random.Random(3)
    for _ in range(30):
        text, styles = clumsy_reference("Display fee A014 / PC-1014 March", rng)
        assert styles
        # Lookalike letters back to digits: the deal's number is still there.
        read = text.translate(str.maketrans("OoIlSBZ", "0011582")).replace(" ", "")
        assert "14" in read or "fourteen" in text.lower(), text
    for _ in range(30):
        note = clumsy_note("Display not set up at the entrance.", rng).lower()
        assert any(word in note for word in ("not", "nt", "nahi", "nhi"))


def test_make_clumsy_changes_only_references_and_notes(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "deductions.csv").write_text(
        "deduction_id,retailer_id,amount,reference_text\n"
        + "".join(
            f"D{i:03},R01,{i * 100},Display fee A014 PC-1014\n" for i in range(20)
        ),
        encoding="utf-8",
    )
    (src / "visits.csv").write_text(
        "visit_id,store_id,rep_notes\n"
        + "".join(
            f"V{i:03},S001,Display was set up at the front.\n" for i in range(20)
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    result = make_clumsy(src, out, deductions=1.0, notes=1.0, seed=1)
    assert result["references_garbled"] > 0
    with (out / "deductions.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["amount"] for row in rows] == [str(i * 100) for i in range(20)]
    changes = json.loads((out / "_key" / "clumsy_changes.json").read_text("utf-8"))
    assert {item["column"] for item in changes["changes"]} <= {
        "reference_text",
        "rep_notes",
    }
    again = tmp_path / "again"
    make_clumsy(src, again, deductions=1.0, notes=1.0, seed=1)
    for name in ("deductions.csv", "visits.csv"):  # same seed, same rewrite
        assert (again / name).read_text("utf-8") == (out / name).read_text("utf-8")
