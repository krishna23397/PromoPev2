from pathlib import Path

from contract.block import make_context
from contract.store import Store

from .block import CheckDataQuality, CheckDataQualityInput


def _store(tmp_path: Path) -> Store:
    folder = tmp_path / "agreements"
    folder.mkdir()
    (folder / "A001.md").write_text(
        "# A001\n\nA001 for R01, monthly fee INR 75000.\n\n## Terms\n"
        "- agreement_id: A001\n- retailer_id: R01\n- promo_code: PC-1001\n"
        "- mechanic: display\n- start_date: 2026-01-01\n- end_date: 2026-03-31\n"
        "- monthly_fee_inr: 50000\n- compliance_threshold_pct: 80\n- stores: S001|S002\n",
        encoding="utf-8",
    )
    (folder / "A001_amend_1.md").write_text(
        "# Amendment\n\n## Terms\n- amendment: 1\n- end_date: 2026-04-30\n",
        encoding="utf-8",
    )
    (tmp_path / "stores.csv").write_text(
        "store_id,retailer_id,region,cluster\nS001,R01,North,C1\nS002,R02,North,C2\n",
        encoding="utf-8",
    )
    (tmp_path / "products.csv").write_text(
        "product_id,brand,category,list_price\nP001,B,snacks,10\n", encoding="utf-8"
    )
    (tmp_path / "deductions.csv").write_text(
        "deduction_id,retailer_id,invoice_id,date,period_start,period_end,amount,stores_cited,reference_text\n"
        'D001,R01,INV1,2026-01-08,2026-01-01,2026-01-31,50000,S001,"A001"\n',
        encoding="utf-8",
    )
    (tmp_path / "visits.csv").write_text(
        "visit_id,store_id,date,display_present,shelf_share_pct,promo_price_seen,out_of_stock,rep_notes\n"
        "V1,S001,2026-01-04,true,130,false,false,\n"
        "V2,S404,2026-01-05,true,30,false,false,\n"
        "V3,S001,2027-02-01,true,30,false,false,\n",
        encoding="utf-8",
    )
    (tmp_path / "sales_weekly.csv").write_text(
        "week,store_id,product_id,units,price\n2026-01-05,S001,P009,-4,10\n",
        encoding="utf-8",
    )
    (tmp_path / "meta.json").write_text(
        '{"statement": 3, "as_of_date": "2026-12-31", "params": {"auto_file_limit_inr": 200000}}',
        encoding="utf-8",
    )
    store = Store()
    store.load_dir(tmp_path)
    return store


def test_every_planted_problem_is_found(tmp_path: Path) -> None:
    ctx = make_context(store=_store(tmp_path))
    out = CheckDataQuality().run(CheckDataQualityInput(), ctx).output
    kinds = {issue.kind for issue in out.issues}
    assert {
        "agreement_prose_conflict",
        "agreement_store_other_retailer",
        "amendment_missing_fields",
        "visit_bad_value",
        "visit_unknown_store",
        "visit_future_date",
        "sales_unknown_product",
        "sales_bad_value",
    } <= kinds
    assert out.errors > 0
    every = {issue.kind: issue for issue in out.issues}
    assert every["visit_bad_value"].line == 2
    assert every["agreement_prose_conflict"].impact


def test_a_check_can_be_switched_off(tmp_path: Path) -> None:
    ctx = make_context(
        store=_store(tmp_path), settings={"disabled_checks": ["visit_future_date"]}
    )
    out = CheckDataQuality().run(CheckDataQualityInput(), ctx).output
    assert "visit_future_date" not in {issue.kind for issue in out.issues}
