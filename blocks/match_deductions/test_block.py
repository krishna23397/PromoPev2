from pathlib import Path

from contract.block import make_context
from contract.store import Store

from .block import MatchDeductions, MatchDeductionsInput

TERMS = """
# Agreement A001

## Terms
- agreement_id: A001
- retailer_id: R01
- promo_code: PC-1001
- mechanic: display
- start_date: 2026-01-01
- end_date: 2026-06-30
- monthly_fee_inr: 50000
- compliance_threshold_pct: 80
- stores: S001|S002
- products: P001
"""


def test_a_space_in_the_code_still_matches(tmp_path: Path) -> None:
    folder = tmp_path / "agreements"
    folder.mkdir()
    (folder / "A001.md").write_text(TERMS, encoding="utf-8")
    (tmp_path / "stores.csv").write_text(
        "store_id,retailer_id,region,cluster\nS001,R01,North,R01-NORTH-01\nS002,R01,North,R01-NORTH-01\n",
        encoding="utf-8",
    )
    (tmp_path / "deductions.csv").write_text(
        "deduction_id,retailer_id,invoice_id,date,period_start,period_end,amount,stores_cited,reference_text\n"
        'D001,R01,INV1,2026-01-08,2026-01-01,2026-01-31,50000,S001|S002,"Trade deduction for A 001"\n',
        encoding="utf-8",
    )
    store = Store()
    store.load_dir(tmp_path)
    ctx = make_context(store=store)
    out = MatchDeductions().run(MatchDeductionsInput(), ctx).output
    assert out.matches[0].agreement_ids == ["A001"]


def _clumsy_folder(tmp_path: Path) -> None:
    folder = tmp_path / "agreements"
    folder.mkdir()
    (folder / "A001.md").write_text(TERMS, encoding="utf-8")
    (folder / "A002.md").write_text(
        TERMS.replace("A001", "A002").replace("PC-1001", "PC-1002"), encoding="utf-8"
    )
    (tmp_path / "stores.csv").write_text(
        "store_id,retailer_id,region,cluster\nS001,R01,North,R01-NORTH-01\nS002,R01,North,R01-NORTH-01\n",
        encoding="utf-8",
    )
    (tmp_path / "deductions.csv").write_text(
        "deduction_id,retailer_id,invoice_id,date,period_start,period_end,amount,stores_cited,reference_text\n"
        'D001,R01,INV1,2026-01-08,2026-01-01,2026-01-31,50000,S001|S002,"Display fee PC-1001"\n'
        'D002,R01,INV2,2026-01-09,2026-01-01,2026-01-31,50000,S001|S002,"7731 / NV R002 26 claim"\n',
        encoding="utf-8",
    )


def test_agentic_without_approval_keeps_free_answers_and_lists_the_cost(
    tmp_path: Path,
) -> None:
    _clumsy_folder(tmp_path)
    store = Store()
    store.load_dir(tmp_path)
    ctx = make_context(store=store, settings={"match_method": "agentic"})
    out = MatchDeductions().run(MatchDeductionsInput(), ctx).output
    assert out.matches[0].agreement_ids == ["A001"]
    plan = store.query("SELECT * FROM clean.match_plan")[0]
    assert plan["needs_model"] == 1
    assert plan["spent_usd"] == 0
    assert "no model" in plan["status"]
    routing = {
        row["deduction_id"]: row
        for row in store.query("SELECT * FROM clean.match_routing")
    }
    assert routing["D001"]["answered_by"] == "rules"
    assert routing["D002"]["answered_by"] == "pending"


def test_agentic_with_approval_asks_the_model_only_about_the_unsure_line(
    tmp_path: Path,
) -> None:
    from contract.model import FakeModel

    _clumsy_folder(tmp_path)
    store = Store()
    store.load_dir(tmp_path)
    model = FakeModel(
        [
            '{"lines": [{"deduction_id": "D002", "agreement_ids": ["A002"], "confidence": 0.9}]}'
        ]
    )
    ctx = make_context(
        store=store,
        model=model,
        settings={"match_method": "agentic", "llm_approved": True},
    )
    out = MatchDeductions().run(MatchDeductionsInput(), ctx).output
    assert {m.deduction_id: m.agreement_ids for m in out.matches} == {
        "D001": ["A001"],
        "D002": ["A002"],
    }
    assert len(model.seen) == 1
    assert "D001" not in model.seen[0][-1].content  # the sure line was not sent
    review = store.query("SELECT * FROM clean.match_review")
    assert [row["deduction_id"] for row in review] == ["D002"]
