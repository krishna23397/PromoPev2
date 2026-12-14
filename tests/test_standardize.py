"""The standardized layer: agreements written by people, read into one canonical form.

Each sample is written the way real agreements arrive: a table, a numbered list,
plain prose, and amendments that change one term at a time.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest

from shelfguard.agreements import parse_terms, read_agreements
from shelfguard.matching import extract_codes, match_one, names_incomplete
from shelfguard.models import Decision, Deduction, Visit
from shelfguard.notes import mechanic_shown, store_complies, visit_out_of_stock
from shelfguard.rules import REVIEW_DATA, hold_incomplete
from shelfguard.standardize import find_dates, parse_date, parse_money, parse_percent

TABLE = """# Trade promotion agreement A001

| Term | Detail |
|---|---|
| Products covered | P0030, P0032 and P0034 |
| Term | 1st Nov 2025 – 30th Apr 2026 |
| Store coverage | S0002, S0011 and S0047 |
| Execution | Extra facings (planogram) |
| Counterparty | Sahyadri Supermarkets (R001) |
| Promotion code | NV-R001-25-8902 |
| Monthly consideration | Rs. 223000 per month |
| Date signed | 11th Oct 2025 |
| Required compliance | 65 percent of visited stores |
| Agreed shelf share | 35 percent |
"""

NUMBERED = """# Trade promotion agreement A002

1. Execution: promotional price shown on the price tag.
2. The agreed compliance threshold is 75 percent of visited stores.
3. Promo code: NV-R001-25-0966.
4. Valid for November 2025 through January 2026.
5. Agreed with Sahyadri Supermarkets (R001).
6. The monthly promotion fee is ₹1.2 lakh.
7. The promotion applies to SKUs P0025.
8. Stores: S0007, S0008 and S0045.

Date signed: 4 October 2025
"""

PROSE = """# Trade promotion agreement A003

Dated 16/10/2025.

Retailer: MetroBasket (R005).
Monthly fee: INR 93,000.
It covers all outlets in cluster R005-PAT-Metro.
Products covered: P0011, P0014.
Mechanic: secondary display at the end-cap.
At least 85 per cent of visited stores must be compliant.
Valid from 01/11/2025 to 31/12/2025, both days included.
Reference code for claims: NV-R005-25-9094.
"""

AMEND_1 = """# Agreement A002: amendment no. 1

| Term | Detail |
|---|---|
| New compliance threshold | 90 percent |
| Signed on | 22 November 2025 |
| Stores (amended) | S0007, S0045 |
"""

AMEND_2 = """# Amendment No. 2 – agreement A002

Dated December 19, 2025.

New monthly fee: Rs. 74000.
"""

STORES = [
    {"store_id": "S0101", "cluster": "R005-PAT-Metro"},
    {"store_id": "S0102", "cluster": "R005-PAT-Metro"},
    {"store_id": "S0103", "cluster": "R005-KOL-Outer"},
]


def test_every_written_date_form_reads_the_same() -> None:
    assert parse_date("1st Nov 2025") == date(2025, 11, 1)
    assert parse_date("December 19, 2025") == date(2025, 12, 19)
    assert parse_date("2026-05-12") == date(2026, 5, 12)
    assert parse_date("16/10/2025") == date(2025, 10, 16)
    month = find_dates("Valid for November 2025 through January 2026")
    assert [month[0].first(), month[1].last()] == [date(2025, 11, 1), date(2026, 1, 31)]
    assert find_dates("Nov'25 claim")[0].first() == date(2025, 11, 1)


def test_the_slash_order_is_a_rule_and_impossible_dates_are_not_guessed() -> None:
    assert parse_date("03/04/2026", "DMY") == date(2026, 4, 3)
    assert parse_date("03/04/2026", "MDY") == date(2026, 3, 4)
    (feb30,) = find_dates("30th Feb 2026")
    assert not feb30.valid and feb30.first() is None
    with pytest.raises(ValueError):
        find_dates("1/2/2026", "YMD")


@pytest.mark.parametrize(
    ("text", "rupees"),
    [
        ("Rs. 223000 per month", 223_000),
        ("₹2,23,000", 223_000),
        ("₹1.2 lakh", 120_000),
        ("INR 93,000", 93_000),
        ("a fee of ₹2 lakh per month", 200_000),
    ],
)
def test_money_in_every_form(text: str, rupees: int) -> None:
    assert parse_money(text) == rupees


def test_percent_in_every_form() -> None:
    assert [parse_percent(t) for t in ("75 percent", "85%", "70 per cent")] == [
        75,
        85,
        70,
    ]


def test_a_table_agreement_reads_whole() -> None:
    terms, quotes = parse_terms(TABLE)
    assert terms == {
        "agreement_id": "A001",
        "products": "P0030|P0032|P0034",
        "start_date": "2025-11-01",
        "end_date": "2026-04-30",
        "stores": "S0002|S0011|S0047",
        "mechanic": "shelf_placement",
        "retailer_id": "R001",
        "promo_code": "NV-R001-25-8902",
        "monthly_fee_inr": "223000",
        "signed_date": "2025-10-11",
        "compliance_threshold_pct": "65",
        "shelf_share_pct": "35",
    }
    # Every term keeps the line it came from, for the evidence pack.
    assert (
        quotes["monthly_fee_inr"] == "| Monthly consideration | Rs. 223000 per month |"
    )


def test_a_numbered_list_and_month_only_dates() -> None:
    terms, _ = parse_terms(NUMBERED)
    assert terms["mechanic"] == "price_cut"
    assert (terms["start_date"], terms["end_date"]) == ("2025-11-01", "2026-01-31")
    assert terms["monthly_fee_inr"] == "120000"
    assert terms["compliance_threshold_pct"] == "75"


def test_prose_with_a_cluster_and_day_first_dates() -> None:
    terms, _ = parse_terms(PROSE)
    assert terms["cluster"] == "R005-PAT-Metro" and "stores" not in terms
    assert terms["mechanic"] == "display"
    assert (terms["start_date"], terms["end_date"]) == ("2025-11-01", "2025-12-31")
    assert terms["signed_date"] == "2025-10-16"
    assert terms["promo_code"] == "NV-R005-25-9094"


def test_amendments_fill_over_the_base_in_number_order() -> None:
    docs = [
        {"id": "A002", "text": NUMBERED},
        {"id": "A002_amend_2", "text": AMEND_2},
        {"id": "A002_amend_1", "text": AMEND_1},
        {"id": "A003", "text": PROSE},
    ]
    read = read_agreements(docs, STORES)
    by_id = {view.agreement_id: view for view in read.views}
    a2 = by_id["A002"]
    assert (a2.threshold_pct, a2.fee) == (90, 74_000)
    assert a2.stores == frozenset({"S0007", "S0045"})
    # Untouched terms stay as the base agreement set them.
    assert a2.mechanic == "price_cut" and a2.promo_code == "NV-R001-25-0966"
    assert a2.deciding("fee") == "A002_amend_2"
    assert a2.deciding("stores") == "A002_amend_1"
    assert a2.deciding("start") == "A002"
    # A cluster becomes its stores.
    assert by_id["A003"].stores == frozenset({"S0101", "S0102"})


def test_an_agreement_missing_a_needed_term_is_held_not_dropped() -> None:
    no_fee = NUMBERED.replace("6. The monthly promotion fee is ₹1.2 lakh.\n", "")
    read = read_agreements([{"id": "A002", "text": no_fee}], STORES)
    assert read.views == []
    held = read.incomplete["A002"]
    assert held.missing == ("monthly_fee_inr",)
    line = _deduction("RE nv r001 25 0966", "R001")
    assert names_incomplete(line, read.incomplete) == held
    assert (
        names_incomplete(_deduction("RE nv r001 25 0966", "R002"), read.incomplete)
        is None
    )
    decision = hold_incomplete(
        Decision("D0001", (), "no_agreement", "", 0, "none", ()),
        held.agreement_id,
        ", ".join(held.missing),
    )
    assert decision.route == REVIEW_DATA
    assert decision.finding == "insufficient_evidence"
    assert "monthly_fee_inr" in (decision.evidence[0].quote or "")


@pytest.mark.parametrize(
    "reference",
    [
        "NV-R001-25-0966",
        "ref: nv-r001-25-0966",
        "RE nv r001 25 0966",
        "ref: NVR001250966",
        "ref: NV R001-25-0966",
        "As per agmt A-002, 11/2025",
        "Agreement a002 - price off 2025-11",
    ],
)
def test_every_spelling_of_a_reference_finds_the_deal(reference: str) -> None:
    views = read_agreements([{"id": "A002", "text": NUMBERED}], STORES).views
    assert match_one(_deduction(reference, "R001"), views) == ["A002"]


def test_literal_matching_takes_only_the_printed_token() -> None:
    assert extract_codes("ref: nv-r001-25-0966", flex=False) == ([], [])
    assert extract_codes("NV-R001-25-0966", flex=False) == ([], ["NV-R001-25-0966"])


def test_a_deal_with_two_mechanics_needs_both_shown() -> None:
    both = "display+price_cut"
    assert mechanic_shown(both, True, None, True, None, "")
    assert not mechanic_shown(both, True, None, False, None, "")
    # A note that takes the price back fails the whole visit.
    assert not mechanic_shown(
        both, True, None, True, None, "till rings up the old rate"
    )


def test_a_note_can_report_a_stock_out_the_box_missed() -> None:
    quiet = _visit(out_of_stock=False, notes="shelf empty, refill pending")
    assert visit_out_of_stock(quiet)
    assert not visit_out_of_stock(
        _visit(out_of_stock=False, notes="stock and setup fine")
    )
    # Two of three visits empty: more than half, so the store fails.
    visits = [quiet, quiet, _visit(out_of_stock=False, notes="")]
    assert not store_complies(visits, "display", None)


def _deduction(reference: str, retailer: str) -> Deduction:
    return Deduction(
        deduction_id="D0001",
        retailer_id=retailer,
        invoice_id="INV-1",
        day=date(2025, 12, 5),
        period_start=date(2025, 11, 1),
        period_end=date(2025, 11, 30),
        amount=50_000,
        stores_cited=("S0007",),
        reference_text=reference,
    )


def _visit(*, out_of_stock: bool, notes: str) -> Visit:
    return Visit(
        visit_id="V1",
        store_id="S0007",
        day=date(2025, 11, 3),
        display_present=True,
        shelf_share_pct=None,
        promo_price_seen=None,
        out_of_stock=out_of_stock,
        rep_notes=notes,
    )


ODD_FEE = """# Trade promotion agreement A004

Retailer: MetroBasket (R005).
Stores: S0101, S0102.
Mechanic: price cut on the listed products.
Compliance threshold: 70%.
Term: Nov 2025 – Dec 2025.
Promotion code: NV-R005-25-1234.
Payment each month 74,000/- by credit note.
"""


def _locating(found: list[dict[str, str]]) -> str:
    return json.dumps({"found": found})


def test_the_model_is_asked_only_for_what_the_rules_missed() -> None:
    from contract.model import FakeModel
    from shelfguard.llm_extract import model_extractor

    seen: list[str] = []

    def reply(messages: list[Any]) -> str:
        seen.append(messages[-1].content)
        return _locating(
            [
                {
                    "term": "monthly_fee_inr",
                    "line": "Payment each month 74,000/- by credit note.",
                    "value": "74000",
                }
            ]
        )

    model = FakeModel([reply])
    docs = [{"id": "A004", "text": ODD_FEE}, {"id": "A002", "text": NUMBERED}]
    read = read_agreements(docs, STORES, extract=model_extractor(model))
    # One call, for the one agreement and the one term the rules could not read.
    assert len(seen) == 1 and "monthly_fee_inr" in seen[0] and "A004" in seen[0]
    assert "compliance_threshold_pct" not in seen[0].split("<document>")[0]
    by_id = {view.agreement_id: view for view in read.views}
    assert by_id["A004"].fee == 74_000
    assert by_id["A004"].quotes["monthly_fee_inr"].startswith("Payment each month")
    assert read.model_read == {"A004": ["monthly_fee_inr"]}


@pytest.mark.parametrize(
    "found",
    [
        # A line that is not in the document.
        [
            {
                "term": "monthly_fee_inr",
                "line": "Monthly fee: Rs. 99000",
                "value": "99000",
            }
        ],
        # A real line, but a number it does not carry.
        [
            {
                "term": "monthly_fee_inr",
                "line": "Payment each month 74,000/- by credit note.",
                "value": "99000",
            }
        ],
    ],
)
def test_a_model_answer_the_document_does_not_carry_is_dropped(
    found: list[dict[str, str]],
) -> None:
    from contract.model import FakeModel
    from shelfguard.llm_extract import model_extractor

    model = FakeModel([_locating(found)])
    read = read_agreements(
        [{"id": "A004", "text": ODD_FEE}], STORES, extract=model_extractor(model)
    )
    assert read.views == [] and read.incomplete["A004"].missing == ("monthly_fee_inr",)


def test_no_model_call_when_every_agreement_reads_whole() -> None:
    from contract.model import FakeModel
    from shelfguard.llm_extract import model_extractor

    model = FakeModel([])  # any call would fail: the script is empty
    read = read_agreements(
        [{"id": "A002", "text": NUMBERED}, {"id": "A001", "text": TABLE}],
        STORES,
        extract=model_extractor(model),
    )
    assert len(read.views) == 2 and read.model_read == {}


# --- prose agreements: several terms per sentence, retailer by name --------------

PROSE_A201 = """# Promotion agreement A201

- Kestrel Mart will run the promotion described below for Test Foods. It applies only in the following stores: S901, S902.
- The retailer will deliver the following mechanic: floor stand.
- The agreement starts on 1 March 2026 and ends on 31 August 2026.
- Fee: Rs 30000 per month. Delivery is accepted when 70 percent of the stores visited comply. Quote promo code KTM4410 on every claim.

Signed on 2026-01-15
"""

SPLIT_SENTENCES = """# Promotion agreement A202

The compliance threshold is 60 percent of visited stores. R09 will run the promotion described below. The promotion runs in all stores in cluster R09-E1. The promotion starts on 1 April 2026. Fee: 1,20,000 per month.

The promotion ends on 30 September 2026. In return for the fee the retailer provides temporary price reduction for the covered products. The promo code for this promotion is ZQB2208.
"""

PROSE_STORES = [
    {"store_id": "S901", "retailer_id": "R08", "cluster": "R08-N1"},
    {"store_id": "S902", "retailer_id": "R08", "cluster": "R08-N1"},
    {"store_id": "S950", "retailer_id": "R09", "cluster": "R09-E1"},
]


def test_a_prose_agreement_reads_every_term_from_shared_sentences() -> None:
    read = read_agreements([{"id": "A201", "text": PROSE_A201}], PROSE_STORES)
    assert read.incomplete == {}
    (view,) = read.views
    assert view.retailer_id == "R08"  # named, not numbered: taken from its stores
    assert view.mechanic == "display"
    assert (view.start, view.end) == (date(2026, 3, 1), date(2026, 8, 31))
    assert (view.fee, view.threshold_pct, view.promo_code) == (30000, 70, "KTM4410")


def test_start_and_end_in_separate_sentences_and_a_bare_fee() -> None:
    read = read_agreements([{"id": "A202", "text": SPLIT_SENTENCES}], PROSE_STORES)
    (view,) = read.views
    assert (view.start, view.end) == (date(2026, 4, 1), date(2026, 9, 30))
    assert view.fee == 120000 and view.threshold_pct == 60
    assert view.mechanic == "price_cut" and view.promo_code == "ZQB2208"
    assert view.stores == frozenset({"S950"})


def test_an_amendment_that_only_moves_the_end_keeps_the_start() -> None:
    amend = "# Amendment 1 to A201\n\nThe agreement now ends on 31 October 2026.\n"
    read = read_agreements(
        [{"id": "A201", "text": PROSE_A201}, {"id": "A201_amend_1", "text": amend}],
        PROSE_STORES,
    )
    (view,) = read.views
    assert (view.start, view.end) == (date(2026, 3, 1), date(2026, 10, 31))
    assert view.file_for["end_date"] == "A201_amend_1"


def test_a_fee_in_lakh_needs_no_rupee_sign() -> None:
    assert parse_money("The monthly fee is 1.5 lakh per month.") == 150000
    assert parse_money("Signed on 2026-01-15") is None


@pytest.mark.parametrize(
    "reference",
    ["short pay PC ktm4410 total 120.50", "scheme KTM-4410 at S901", "ktm4410 Mar-26"],
)
def test_an_agreements_own_code_matches_in_any_spelling(reference: str) -> None:
    views = read_agreements([{"id": "A201", "text": PROSE_A201}], PROSE_STORES).views
    line = _deduction(reference, "R08")
    assert match_one(line, views) == ["A201"]


def test_a_named_code_no_agreement_has_is_no_agreement() -> None:
    views = read_agreements([{"id": "A201", "text": PROSE_A201}], PROSE_STORES).views
    # The stores alone would pick A201; the made-up code says otherwise.
    line = _deduction("listing support scheme QQQ9999 stores S901", "R08")
    assert match_one(line, views) == []


@pytest.mark.parametrize(
    ("notes", "display", "price"),
    [
        ("floor stand missing", True, False),
        ("gondola end not built", True, False),
        ("no promotional price shown", False, True),
        ("shelf still at the normal price", False, True),
        ("no parking near the display", False, False),
        ("no complaints, display up", False, False),
        ("price cut tags on every facing", False, False),
    ],
)
def test_a_note_of_absence_takes_the_tick_away(
    notes: str, display: bool, price: bool
) -> None:
    from shelfguard.notes import notes_cancel_display, notes_cancel_price

    assert (notes_cancel_display(notes), notes_cancel_price(notes)) == (display, price)


def test_amounts_keep_their_paise() -> None:
    from shelfguard.csvdata import money

    assert money("91883.07") == 91883.07
    assert money("64104") == 64104 and isinstance(money("64104"), int)
    assert money("81242.00") == 81242


@pytest.mark.parametrize(
    "reference",
    [
        "trade promo amt 127849.31 Agmt A201",
        "trade promo amount 186000.00 A201",
        "trade promo May 2026 A201",
    ],
)
def test_words_after_promo_are_not_a_made_up_code(reference: str) -> None:
    # "amt 127849" or "May 2026" after "promo" is not a code, so the named id stands.
    views = read_agreements([{"id": "A201", "text": PROSE_A201}], PROSE_STORES).views
    assert match_one(_deduction(reference, "R08"), views) == ["A201"]


CATALOGUE = [
    {"product_id": "P001", "brand": "Ravenfield", "category": "beverages"},
    {"product_id": "P002", "brand": "Ravenfield", "category": "personal_care"},
    {"product_id": "P003", "brand": "Ravenfield", "category": "beverages"},
    {"product_id": "P004", "brand": "Crestmoor", "category": "beverages"},
]


@pytest.mark.parametrize(
    ("sentence", "ids"),
    [
        ("The covered products are Ravenfield beverages.", ("P001", "P003")),
        ("It covers Ravenfield personal care only.", ("P002",)),
        ("It covers all Ravenfield products.", ("P001", "P002", "P003")),
        ("The covered range is the whole Crestmoor range.", ("P004",)),
    ],
)
def test_a_range_named_in_words_becomes_product_ids(
    sentence: str, ids: tuple[str, ...]
) -> None:
    text = (
        "R04 will run the promotion in stores S001, S002. The promotion starts on "
        "1 April 2026. The promotion ends on 30 September 2026. Fee: 50,000 per month. "
        f"The compliance threshold is 80 percent. The mechanic agreed is display. {sentence}"
    )
    read = read_agreements([{"id": "A900", "text": text}], [], products=CATALOGUE)
    assert read.views[0].products == ids


def test_product_ids_written_out_win_over_a_named_range() -> None:
    text = (
        "R04 will run the promotion in stores S001. The promotion starts on 1 April 2026. "
        "The promotion ends on 30 September 2026. Fee: 50,000 per month. The compliance "
        "threshold is 80 percent. The mechanic agreed is display. "
        "Covered products: P004. Halvora Consumer Products supplies Ravenfield goods."
    )
    read = read_agreements([{"id": "A901", "text": text}], [], products=CATALOGUE)
    assert read.views[0].products == ("P004",)
