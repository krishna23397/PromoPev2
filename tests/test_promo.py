"""Rules file, data-quality gate, and the assistant's tools."""

from __future__ import annotations

from pathlib import Path

from shelfguard.quality import review_data, scan
from shelfguard.rules_config import load_rules, set_rule


def test_rules_round_trip(tmp_path: Path) -> None:
    (tmp_path / "usecase").mkdir()
    (tmp_path / "usecase" / "rules.yaml").write_text(
        "auto_file_limit_inr: 200000\ndata_quality_gate: false\n",
        encoding="utf-8",
    )
    # The first, flat layout is still read and its keys still accepted.
    assert load_rules(tmp_path)["data_quality"]["gate"] is False
    updated = set_rule("data_quality_gate", "true", tmp_path)
    assert updated["data_quality"]["gate"] is True
    assert load_rules(tmp_path)["data_quality"]["gate"] is True
    updated = set_rule("findings.coverage_min", "2/3", tmp_path)
    assert load_rules(tmp_path)["findings"]["coverage_min"] == "2/3"


def test_a_bad_rule_value_is_refused(tmp_path: Path) -> None:
    for key, value in (
        ("findings.coverage_min", "3/2"),
        ("matching.method", "telepathy"),
        ("findings.check_order", "duplicate,guesswork"),
    ):
        try:
            set_rule(key, value, tmp_path)
        except ValueError:
            continue
        raise AssertionError(f"{key}={value} was accepted")


def test_step_overrides_follow_the_rules(tmp_path: Path) -> None:
    from shelfguard.rules_config import step_overrides

    rules = load_rules(tmp_path)
    rules["matching"]["method"] = "cascade"
    rules["data_quality"]["gate"] = True
    offline = step_overrides(rules, has_model=False)
    assert offline["matched"]["match_method"] == "normalized"
    assert offline["proof"]["data_quality_gate"] is True
    assert step_overrides(rules, has_model=True)["matched"]["match_method"] == "cascade"


def test_unknown_rule_is_refused(tmp_path: Path) -> None:
    try:
        set_rule("finding_order", "valid", tmp_path)
    except ValueError as exc:
        assert "not a rule" in str(exc)
    else:
        raise AssertionError("expected a refusal")


def test_incomplete_agreement_is_review_data(tmp_path: Path) -> None:
    data = tmp_path / "data"
    (data / "agreements").mkdir(parents=True)
    (data / "agreements" / "A999.md").write_text(
        "# A999\n\n## Terms\n- agreement_id: A999\n- retailer_id: R01\n- start_date: 2026-06-01\n- end_date: 2026-01-01\n",
        encoding="utf-8",
    )
    (data / "stores.csv").write_text("store_id,cluster\nS001,C01\n", encoding="utf-8")
    (data / "visits.csv").write_text(
        "visit_id,store_id,date,display_present,shelf_share_pct,promo_price_seen,out_of_stock,rep_notes\n"
        "V1,S998,2026-01-04,true,10,false,true,missing store\n",
        encoding="utf-8",
    )
    (data / "sales_weekly.csv").write_text(
        "week,store_id,product_id,units,price\n2026-01-05,S999,P001,4,10\n",
        encoding="utf-8",
    )
    issues = scan(data, tmp_path)
    kinds = {row["kind"] for row in issues}
    assert "agreement_missing_fields" in kinds
    assert "agreement_dates_reversed" in kinds
    assert "visit_unknown_store" in kinds
    assert "sales_unknown_store" in kinds
    report = review_data(data, tmp_path)
    assert report["gate"] == "off"
    assert report["route"] == "allowed"
